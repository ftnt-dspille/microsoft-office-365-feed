"""Checks on the allow-list sync collection in playbooks/playbooks.json (built by playbooks/build.py).

The sync writes Microsoft's Office 365 endpoint allow-list to the allow_list_entries module. It is not
threat intelligence: no step writes threat_intel_feeds or indicators.

Offline: reads the committed JSON, info.json and the README. The feed-ingest validator runs only when
fsrpb is available (FSRPB_BIN or on PATH); otherwise that one test is skipped with the reason.
"""
import json
import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest

from office365_feed_v2.typed.models import FetchIndicatorIn

REPO = Path(__file__).resolve().parent.parent
INFO = json.loads((REPO / "info.json").read_text())
SLUG = INFO["name"]
VERSION = INFO["version"]
UUID = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")
IBF_STEP_TYPE = "7b221880-716b-4726-a2ca-5e568d330b3e"
DECISION_STEP_TYPE = "12254cf5-5db7-4b1a-8cb1-3af081924b28"


@pytest.fixture(scope="module")
def envelope():
    return json.loads((REPO / "playbooks" / "playbooks.json").read_text())


@pytest.fixture(scope="module")
def feed(envelope):
    matches = [c for c in envelope["data"] if c["name"].startswith("Sample - ") and SLUG in str(c.get("recordTags"))]
    assert len(matches) == 1, "exactly one allow-list sync collection expected"
    return matches[0]


def _wf(feed, name_part):
    found = [w for w in feed["workflows"] if name_part in w["name"]]
    assert len(found) == 1, f"workflow matching {name_part!r}"
    return found[0]


def _steps(wf):
    return {s["name"]: s for s in wf["steps"]}


def _fetch_and_create(feed):
    return next(w for w in feed["workflows"] if {"fetch", "create"} <= set(w.get("recordTags") or []))


def _all_steps(envelope):
    for coll in envelope["data"]:
        for wf in coll.get("workflows", []):
            for step in wf.get("steps", []):
                yield coll, wf, step


# --- collection identity and info.json -------------------------------------------------------

def test_version_is_2_0_3():
    assert VERSION == "2.0.3"


def test_collection_name_is_marked_allow_list_sync(feed):
    assert feed["name"] == f"Sample - Allow-List Sync - {INFO['label']} - {VERSION}"


def test_three_workflows_with_the_expected_names(feed):
    names = [w["name"] for w in feed["workflows"]]
    assert names[0] == "Get Allow-List Entries"
    assert names[1] == f"> {INFO['label']} > Allow-List Sync > Fetch and Create"
    assert names[2] == f"{INFO['label']} > Allow-List Sync > Ingest"


def test_collection_and_workflow_descriptions_say_allow_list_not_threat_intel(feed):
    assert "allow-list" in feed["description"].lower()
    assert "NOT threat intelligence" in feed["description"]
    for wf in feed["workflows"]:
        assert "threat intelligence" not in wf["description"].lower() or "not threat intelligence" in wf["description"].lower(), wf["name"]


def test_info_declares_allow_list_and_no_threat_intel_claim():
    assert "ThreatIntel" not in INFO["tags"]
    assert INFO["tags"] == ["AllowList"]
    assert INFO["ingestion_supported"] is True
    assert "scheduled" in INFO["ingestion_modes"]
    modules = set(INFO["ingestion_preferences"]["modules"])
    assert modules == {"allow_list_entries"}
    assert not modules & {"threat_intel_feeds", "indicators"}


def test_no_threat_intel_configuration_remains(feed):
    assert INFO["ingestion_config_schema"] == []
    fc = _fetch_and_create(feed)
    config = _steps(fc)["Configuration"]["arguments"]
    for key in ("reputation", "tlp", "confidence", "expiry", "tlp_map", "reputation_map", "type_of_feed_map"):
        assert key not in config, key
    assert _steps(fc)["Start"]["arguments"]["step_variables"]["_configuration_schema"] == "[]"


# --- pins and box-specific values -------------------------------------------------------------

def test_own_connector_steps_pinned_to_info_version_and_default_config(envelope):
    own = [(wf, s) for _c, wf, s in _all_steps(envelope) if (s.get("arguments") or {}).get("connector") == SLUG]
    assert own, "no own-connector steps"
    for wf, step in own:
        args = step["arguments"]
        assert args["version"] == VERSION, (wf["name"], step["name"])
        assert args["config"] == "", (wf["name"], step["name"])


def test_no_box_configuration_uuid_in_the_file(envelope):
    for _c, wf, step in _all_steps(envelope):
        cfg = (step.get("arguments") or {}).get("config")
        assert not (isinstance(cfg, str) and UUID.match(cfg)), (wf["name"], step["name"])


def test_one_envelope_holds_use_cases_and_the_feed(envelope):
    names = [c["name"] for c in envelope["data"]]
    assert any(n.startswith("SOC Use Cases - Microsoft Office 365 feed v2") for n in names)
    assert any(n.startswith("Sample - ") for n in names)


# --- Get Indicators, Fetch and Create, Ingest -------------------------------------------------

def test_fetch_step_params_match_the_typed_input_model(envelope, feed):
    fetch_steps = [s for _c, _w, s in _all_steps(envelope)
                   if (s.get("arguments") or {}).get("operation") == "fetch_indicator"]
    assert len(fetch_steps) >= 3
    fields = set(FetchIndicatorIn.model_fields)
    for step in fetch_steps:
        params = step["arguments"]["params"]
        assert set(params) <= fields, step["name"]
        if not any(isinstance(v, str) and "{{" in v for v in params.values()):
            FetchIndicatorIn.model_validate(params)
    get_params = _steps(_wf(feed, "Get Allow-List Entries"))["Fetch Indicators"]["arguments"]["params"]
    assert FetchIndicatorIn.model_validate(get_params).indicator_type == "Both"


def test_fetch_and_create_ingests_the_whole_feed(feed):
    params = _steps(_fetch_and_create(feed))["Fetch Indicators"]["arguments"]["params"]
    assert params["limit"] == 0
    assert params["indicator_type"] == "Both"
    assert params["last_pull_time"] == "{{vars.input.params.lastPullTime}}"


def test_build_list_reads_the_connector_output_under_data(feed):
    build = _steps(_fetch_and_create(feed))["Build Feed List"]["arguments"]["data"]
    assert "Fetch_Indicators.data.indicators" in build


def test_ingest_bulk_feed_resource_fields_and_bulk_loop(feed):
    seen = 0
    for wf in feed["workflows"]:
        for step in wf["steps"]:
            if step.get("stepType", "").endswith(IBF_STEP_TYPE):
                seen += 1
                args = step["arguments"]
                resource = args["resource"]
                for field in ("value", "type", "serviceArea", "source", "sourceId", "sourceData"):
                    assert field in resource, field
                assert args["for_each"]["__bulk"] is True
                assert args["when"], "IBF step needs a when guard"
                assert args["collection"] == "/api/ingest-feeds/allow_list_entries"
    assert seen == 1


def test_allow_list_resource_carries_no_threat_intel_fields(feed):
    resource = _steps(_fetch_and_create(feed))["Create Record"]["arguments"]["resource"]
    for field in ("typeOfFeed", "tLP", "reputation", "confidence", "expiresOn"):
        assert field not in resource, field


def test_no_step_writes_threat_intel(envelope):
    """Nothing in the envelope targets threat_intel_feeds or indicators, as a collection or a module."""
    forbidden = ("threat_intel_feeds", "/api/3/indicators", "/api/ingest-feeds/indicators", "upsert/indicators")
    for coll, wf, step in _all_steps(envelope):
        args = step.get("arguments") or {}
        target = " ".join(str(args.get(k, "")) for k in ("collection", "resource", "workflowReference"))
        for bad in forbidden:
            assert bad not in target, (coll["name"], wf["name"], step["name"], bad)
    text = json.dumps(envelope)
    for bad in forbidden:
        assert bad not in text, bad


def test_allow_list_target_is_the_only_sync_write(feed):
    ibf_targets = {s["arguments"]["collection"] for wf in feed["workflows"] for s in wf["steps"]
                   if s.get("stepType", "").endswith(IBF_STEP_TYPE)}
    assert ibf_targets == {"/api/ingest-feeds/allow_list_entries"}


def test_ingest_invokes_the_fetch_and_create_child(feed):
    ingest = next(w for w in feed["workflows"] if w["name"].endswith("> Ingest"))
    invoke = _steps(ingest)["Fetch Indicators"]["arguments"]["workflowReference"]
    assert invoke == f"/api/3/workflows/{_fetch_and_create(feed)['uuid']}"


def test_ingest_has_macro_get_and_update(feed):
    ingest = next(w for w in feed["workflows"] if w["name"].endswith("> Ingest"))
    ops = [s["arguments"].get("operation") for s in ingest["steps"]]
    assert "make_cyops_request" in ops and "updatemacro" in ops
    get = next(s for s in ingest["steps"] if s["arguments"].get("operation") == "make_cyops_request")
    assert "dynamic-variable" in get["arguments"]["params"]["iri"]


def test_every_step_is_reachable_from_its_start(feed):
    for wf in feed["workflows"]:
        by_uuid = {s["uuid"]: s for s in wf["steps"]}
        start = wf["triggerStep"].rsplit("/", 1)[-1]
        assert start in by_uuid, wf["name"]
        edges = {}
        for route in wf.get("routes", []):
            edges.setdefault(route["sourceStep"].rsplit("/", 1)[-1], []).append(route["targetStep"].rsplit("/", 1)[-1])
        for step in wf["steps"]:
            for cond in (step.get("arguments") or {}).get("conditions", []) or []:
                if cond.get("step_iri"):
                    edges.setdefault(step["uuid"], []).append(cond["step_iri"].rsplit("/", 1)[-1])
        seen, todo = set(), [start]
        while todo:
            node = todo.pop()
            if node in seen:
                continue
            seen.add(node)
            todo.extend(edges.get(node, []))
        unreachable = [s["name"] for s in wf["steps"] if s["uuid"] not in seen]
        assert not unreachable, (wf["name"], unreachable)


def test_decision_steps_have_a_default_or_both_branches(feed):
    for wf in feed["workflows"]:
        for step in wf["steps"]:
            if step.get("stepType", "").endswith(DECISION_STEP_TYPE):
                conds = step["arguments"]["conditions"]
                assert any(c.get("default") for c in conds), (wf["name"], step["name"])


# --- feed-ingest validator, documentation -----------------------------------------------------

def test_feed_ingest_validator_reports_no_fail_level_issues(feed, tmp_path):
    exe = os.environ.get("FSRPB_BIN") or shutil.which("fsrpb")
    if not exe:
        pytest.skip("fsrpb not available; set FSRPB_BIN to run the feed-ingest validator")
    path = tmp_path / "feed.json"
    path.write_text(json.dumps({"type": "workflow_collections", "data": [feed]}))
    run = subprocess.run([exe, "validate-ingestion", str(path), "--rulesets", "feed-ingest",
                          "--info-json", str(REPO / "info.json"), "--json"], capture_output=True, text=True)
    assert run.returncode == 0, run.stderr
    issues = json.loads(run.stdout or "[]")
    assert [i for i in issues if i.get("severity") == "fail"] == []


def test_readme_leads_with_the_allow_list_caveat():
    text = (REPO / "README.md").read_text()
    assert "Allow-list sync" in text
    assert "not threat intelligence" in text.lower()
    assert "allow_list_entries" in text
    assert "threat_intel_feeds" in text  # named only to say it is not written
    assert text.index("not threat intelligence") < text.index("Setup and live proof")


def test_release_notes_have_the_2_0_3_entry():
    notes = (REPO / "release_notes.md").read_text()
    assert "## 2.0.3" in notes
    assert "allow-list" in notes.lower()
