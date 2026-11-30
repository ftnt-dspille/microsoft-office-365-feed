"""Checks on the threat-feed ingestion collection in playbooks/playbooks.json (built by playbooks/build.py).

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
    assert len(matches) == 1, "exactly one threat-feed collection expected"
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

def test_collection_name_tracks_info_version(feed):
    assert feed["name"] == f"Sample - {INFO['label']} - {VERSION}"


def test_three_workflows_with_the_expected_names(feed):
    names = [w["name"] for w in feed["workflows"]]
    assert names[0] == "Get Indicators"
    assert names[1] == f"> {INFO['label']} > Fetch and Create"
    assert names[2] == f"{INFO['label']} > Ingest"


def test_info_declares_threatintel_and_scheduled_ingestion():
    assert "ThreatIntel" in INFO["tags"]
    assert INFO["ingestion_supported"] is True
    assert "scheduled" in INFO["ingestion_modes"]
    assert set(INFO["ingestion_preferences"]["modules"]) >= {"threat_intel_feeds"}


def test_ingestion_config_fields_are_read_by_create_record(feed):
    names = {f["name"] for f in INFO["ingestion_config_schema"]}
    assert names == {"reputation", "tlp", "confidence", "expiry"}
    config = _steps(_fetch_and_create(feed))["Configuration"]["arguments"]
    assert names <= set(config)
    resource = json.dumps(_steps(_fetch_and_create(feed))["Create Record"]["arguments"]["resource"])
    for var in ("vars.tlp", "vars.reputation", "vars.confidence", "vars.expiry"):
        assert var in resource, f"Create Record does not read {var}"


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
    get_params = _steps(_wf(feed, "Get Indicators"))["Fetch Indicators"]["arguments"]["params"]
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
    for wf in feed["workflows"]:
        for step in wf["steps"]:
            if step.get("stepType", "").endswith(IBF_STEP_TYPE):
                args = step["arguments"]
                resource = args["resource"]
                for field in ("value", "source", "sourceId", "sourceData"):
                    assert field in resource, field
                assert args["for_each"]["__bulk"] is True
                assert args["when"], "IBF step needs a when guard"
                assert args["collection"] == "/api/ingest-feeds/threat_intel_feeds"


def test_type_of_feed_lookup_matches_the_connector_type_values(feed):
    resource = _steps(_fetch_and_create(feed))["Create Record"]["arguments"]["resource"]
    assert "vars.item.type | lower" in resource["typeOfFeed"]
    tif_map = _steps(_fetch_and_create(feed))["Configuration"]["arguments"]["type_of_feed_map"]
    assert "'ip':" in tif_map and "'url':" in tif_map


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


def test_readme_carries_the_false_positive_caveat():
    text = (REPO / "README.md").read_text()
    assert "Data ingestion" in text
    assert "allow-list" in text and "false positive" in text.lower()


def test_release_notes_have_the_2_0_2_entry():
    assert "## 2.0.2" in (REPO / "release_notes.md").read_text()
