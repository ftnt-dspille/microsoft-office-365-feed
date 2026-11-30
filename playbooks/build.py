#!/usr/bin/env python3
"""Build playbooks/playbooks.json: the single compiled output for this connector.

It holds two workflow collections in one FortiSOAR import envelope:

- the use-case collection, compiled from playbooks/playbooks.yaml (validate, then compile);
- the allow-list sync collection (Get Allow-List Entries, the Fetch and Create child and the Ingest
  orchestrator), generated from info.json by `fsrpb generate-recipe --kind threat-feed`, retargeted to
  the allow-list module (ALLOW_LIST_MODULE) by fix_feed, validated against the feed-ingest ruleset.

Both collections are pinned to info.json's version and to the box's default configuration
(no configuration UUID is written).

IMPORTANT: the sync reads Microsoft's public Office 365 endpoints list, which is an allow-list of
Microsoft's own service addresses and URLs. It is NOT threat intelligence. The collection writes to
ALLOW_LIST_MODULE and never to threat_intel_feeds or indicators (assert_no_threat_intel_target).
Other playbooks use those entries to skip blocking Microsoft services (see README, "Allow-list sync").

Usage: python3 playbooks/build.py [--db PATH]
Environment:
  FSRPB_BIN   fsrpb executable (default: fsrpb on PATH)
  PYTHONPATH  pyfsr with connector_live must be importable for the pins (a pyfsr checkout's src),
              and the framework build must have the threat-feed generator
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
YAML = ROOT / "playbooks" / "playbooks.yaml"
JSON = ROOT / "playbooks" / "playbooks.json"
INFO = ROOT / "info.json"
DEFAULT_DB = ROOT / ".cache" / "fsr_reference_159.db"

# The allow-list target. No FortiSOAR stock module is an allow or reference list (the stock schema
# has threat_intel_feeds and indicators only, both threat-intelligence modules). This custom module must be
# created on a box before the sync runs (provision_module). It is not in the stock schema.
ALLOW_LIST_MODULE = "allow_list_entries"
ALLOW_LIST_TAG = "AllowList"
THREAT_INTEL_TAG = "ThreatIntel"
COLLECTION_PREFIX = "Sample - Allow-List Sync - "
# Words that must not appear as a write target anywhere in the envelope.
FORBIDDEN_TARGETS = ("threat_intel_feeds", "/api/3/indicators", "/api/ingest-feeds/indicators",
                     "upsert/indicators", "api/3/indicators/")
# Threat-intel fields the generator adds from the ingestion configuration. An allow-list entry has none.
THREAT_CONFIG_FIELDS = ("reputation", "tlp", "confidence", "expiry")
THREAT_MAP_KEYS = ("tlp_map", "reputation_map", "type_of_feed_map")
GET_TITLE = "Get Allow-List Entries"

# The feed's own sample rows for the mapping preview (env_setup). Shaped like fetch_indicator output.
FEED_SAMPLE = [
    {"value": "13.107.6.0/24", "type": "IP", "serviceArea": "Exchange"},
    {"value": "outlook.office365.com", "type": "URL", "serviceArea": "Exchange"},
]

ALLOW_LIST_DESCRIPTION = (
    "Allow-list sync: Microsoft Office 365 endpoints (Microsoft's own service IPs and URLs) written to the "
    "allow_list_entries module so other playbooks can skip blocking them. NOT threat intelligence: these are "
    "not malicious indicators. Do not use them to create threat indicators.")



def fsrpb_bin() -> str:
    exe = os.environ.get("FSRPB_BIN") or shutil.which("fsrpb")
    if not exe:
        sys.exit("fsrpb not on PATH (set FSRPB_BIN to the executable)")
    return exe


def load_info() -> dict:
    return json.loads(INFO.read_text(encoding="utf-8"))


def fetch_op_name(info: dict) -> str:
    for op in info.get("operations") or []:
        if (op.get("annotation") or "").lower() == "fetch_indicators":
            return op["operation"]
    raise SystemExit("info.json has no operation annotated fetch_indicators")


# --- use-case collection ----------------------------------------------------------------------

def compile_use_cases(db: Path, tmp: Path) -> dict:
    if not db.exists():
        sys.exit("catalog copy missing: {0}\nwarm it: PYFSR_INSTANCE=159 fsrpb warmup --db {0} --label 159".format(db))
    base = [fsrpb_bin(), "--db", str(db)]
    check = subprocess.run(base + ["validate", str(YAML)], capture_output=True, text=True)
    if check.returncode != 0 or "error" in check.stdout.lower():
        sys.stderr.write(check.stdout + check.stderr)
        sys.exit("validate failed; playbooks.json not written")
    out = tmp / "use-cases.json"
    subprocess.run(base + ["compile", str(YAML), "-o", str(out)], check=True)
    return json.loads(out.read_text(encoding="utf-8"))


# --- allow-list sync collection (generated as a threat-feed recipe, then retargeted) ----------

def generate_feed(tmp: Path) -> dict:
    out = tmp / "feed-generated.json"
    subprocess.run([fsrpb_bin(), "generate-recipe", "--kind", "threat-feed", "--info-json", str(INFO),
                    "--skip-prechecks", "-o", str(out)], check=True)
    return json.loads(out.read_text(encoding="utf-8"))


def _is_fetch_and_create(wf: dict) -> bool:
    return {"fetch", "create"} <= set(wf.get("recordTags") or [])


def fix_feed(feed: dict, info: dict) -> list[str]:
    """Corrections to the generator's output that this connector needs. Each one fails loudly if its
    step is missing, so a generator change cannot silently skip a fix.

    1. Build Feed List read vars.steps.Fetch_Indicators.indicators. The connector step's output sits
       under .data (the same convention the use-case playbooks use), so the list was always empty.
    2. Ingestion takes the whole feed: the Fetch Indicators limit is 0 (the operation default is 10).
    3. The mapping preview sample uses feed-shaped rows, not the generator's placeholder rows.
    4. Allow-list target: Ingest Bulk Feed writes to the allow-list module, with the allow-list fields
       (value, type, serviceArea, source, sourceId, sourceData). The generator's threat-intel fields
       (typeOfFeed, tLP, reputation, confidence, expiresOn) are dropped, and the threat-intel
       configuration (reputation, TLP, confidence, expiry and their picklist maps) is removed.
    5. Names, descriptions and tags say allow-list sync, not threat intelligence.
    """
    applied = []
    label, version = info["label"], info["version"]
    data = feed["data"][0]
    fc = [wf for wf in data["workflows"] if _is_fetch_and_create(wf)]
    if len(fc) != 1 or len(data["workflows"]) != 3:
        raise SystemExit("expected Get Indicators, Fetch and Create and Ingest; generator output changed")
    wf_get = next(wf for wf in data["workflows"] if wf is not fc[0] and wf["name"] == "Get Indicators")
    wf_fc = fc[0]
    steps = {s["name"]: s for s in wf_fc["steps"]}

    steps["Build Feed List"]["arguments"]["data"] = (
        "{{ vars.steps.Fetch_Indicators.data.indicators | default([]) }}")
    applied.append("build-feed-list")

    params = steps["Fetch Indicators"]["arguments"]["params"]
    if "limit" not in params:
        raise SystemExit("generator output has no limit param on Fetch Indicators; review fix_feed")
    params["limit"] = 0
    applied.append("ingest-all-limit")

    steps["Return Sample Data"]["arguments"]["data"] = json.dumps(FEED_SAMPLE, indent=2)
    applied.append("feed-shaped-sample")

    ibf = steps["Create Record"]["arguments"]
    if ibf.get("collection") != "/api/ingest-feeds/threat_intel_feeds":
        raise SystemExit("generator output no longer targets threat_intel_feeds on Create Record; review fix_feed")
    ibf["collection"] = f"/api/ingest-feeds/{ALLOW_LIST_MODULE}"
    ibf["resource"] = {
        "value": "{{vars.item.value}}",
        "type": "{{vars.item.type}}",
        "serviceArea": "{{vars.item.serviceArea}}",
        "source": label,
        "sourceId": "{{vars.item.value}}",
        "sourceData": "{{vars.item | toJSON}}",
        "__replace": "",
    }
    applied.append("allow-list-target")

    start_vars = steps["Start"]["arguments"]["step_variables"]
    if "_configuration_schema" not in start_vars:
        raise SystemExit("generator output has no _configuration_schema on Start; review fix_feed")
    start_vars["_configuration_schema"] = "[]"
    cfg = steps["Configuration"]["arguments"]
    removed = [k for k in THREAT_CONFIG_FIELDS + THREAT_MAP_KEYS if cfg.pop(k, None) is not None]
    if not removed:
        raise SystemExit("generator output has no threat configuration on Configuration; review fix_feed")
    applied.append("no-threat-config")

    # names, descriptions and tags
    wf_fc["name"] = f"> {label} > Allow-List Sync > Fetch and Create"
    wf_fc["description"] = "Allow-list sync: fetch the Office 365 endpoint allow-list and upsert each entry. Called as a child workflow."
    wf_get["name"] = GET_TITLE
    wf_get["description"] = "Manually fetch the Office 365 endpoint allow-list entries. Diagnostic / on-demand. Not threat intelligence."
    get_start = next(s for s in wf_get["steps"] if s["name"] == "Start")
    get_start["arguments"]["title"] = f"{label}: {GET_TITLE}"
    ingest = next(wf for wf in data["workflows"] if wf["name"].endswith("> Ingest"))
    ingest["name"] = f"{label} > Allow-List Sync > Ingest"
    ingest["description"] = ("Scheduled allow-list sync orchestrator for " + label + ". Maintains the per-install "
                             "LastPullTime macro. Writes allow-list entries, not threat intelligence.")
    data["name"] = COLLECTION_PREFIX + label + " - " + version
    data["description"] = ALLOW_LIST_DESCRIPTION
    data["recordTags"] = sorted(set(_retag(data.get("recordTags") or [])) | {ALLOW_LIST_TAG})
    feed["exported_tags"] = sorted(set(_retag(feed.get("exported_tags") or [])) | {ALLOW_LIST_TAG})
    applied.append("allow-list-names-and-tags")
    return applied


def _retag(tags: list[str]) -> list[str]:
    return [ALLOW_LIST_TAG if t == THREAT_INTEL_TAG else t for t in tags]


def assert_no_threat_intel_target(envelope: dict) -> None:
    """Refuse to write a file in which any step or collection targets threat_intel_feeds or indicators."""
    text = json.dumps(envelope)
    hits = [target for target in FORBIDDEN_TARGETS if target in text]
    if hits:
        sys.exit("threat-intel write target found in the envelope: " + ", ".join(hits))
    if ALLOW_LIST_TAG not in text:
        sys.exit("allow-list tag missing from the envelope; the sync is not marked")


def pin_and_clear_config(data: list[dict], name: str, version: str) -> None:
    """Pin own-connector steps to info.json's version and the box default configuration, and strip any
    other box configuration UUID. Uses pyfsr.connector_live, the same helpers the live harness uses."""
    try:
        from pyfsr.connector_live import pin_own_connector, strip_box_config_ids
    except ImportError as exc:
        sys.exit("pyfsr.connector_live not importable ({0}); point PYTHONPATH at a pyfsr checkout".format(exc))
    envelope = {"data": data}
    for coll in data:
        for wf in coll.get("workflows", []):
            for step in wf.get("steps", []):
                args = step.get("arguments")
                if isinstance(args, dict) and args.get("connector") == name:
                    args["config"] = ""  # the generator's placeholder is not a UUID, so the helper keeps it
    pin_own_connector(envelope, name, version)
    strip_box_config_ids(envelope)


def validate_feed(feed: dict, tmp: Path) -> None:
    path = tmp / "feed-validate.json"
    path.write_text(json.dumps(feed, indent=2), encoding="utf-8")
    run = subprocess.run([fsrpb_bin(), "validate-ingestion", str(path), "--rulesets", "feed-ingest",
                          "--info-json", str(INFO), "--json"], capture_output=True, text=True)
    if run.returncode != 0:
        sys.stderr.write(run.stdout + run.stderr)
        sys.exit("validate-ingestion failed")
    issues = json.loads(run.stdout or "[]")
    fails = [i for i in issues if i.get("severity") == "fail"]
    for issue in issues:
        print("  {severity} {rule_id}: {message}".format(**issue), file=sys.stderr)
    if fails:
        sys.exit("feed-ingest validation has {0} fail-level issue(s); playbooks.json not written".format(len(fails)))


# --- assembly ---------------------------------------------------------------------------------

def merge(use_cases: dict, feed: dict) -> dict:
    tags = sorted(set(use_cases.get("exported_tags") or []) | set(feed.get("exported_tags") or []))
    return {
        "type": "workflow_collections",
        "macros": use_cases.get("macros") or [],
        "exported_tags": tags,
        "data": list(use_cases.get("data") or []) + list(feed.get("data") or []),
    }


def zero_compile_times(node) -> None:
    """The compiler stamps lastModifyDate with the build time. Zero it so two builds of the same input are
    byte-identical."""
    if isinstance(node, dict):
        for key, value in node.items():
            if key == "lastModifyDate":
                node[key] = 0
            else:
                zero_compile_times(value)
    elif isinstance(node, list):
        for item in node:
            zero_compile_times(item)


def main(argv: list[str]) -> None:
    db = Path(argv[argv.index("--db") + 1]) if "--db" in argv else DEFAULT_DB
    info = load_info()
    name, version = info["name"], info["version"]
    with tempfile.TemporaryDirectory() as tmp_dir:
        tmp = Path(tmp_dir)
        use_cases = compile_use_cases(db, tmp)
        feed = generate_feed(tmp)
        applied = fix_feed(feed, info)
        validate_feed(feed, tmp)
        envelope = merge(use_cases, feed)
        pin_and_clear_config(envelope["data"], name, version)
        zero_compile_times(envelope)
        assert_no_threat_intel_target(envelope)
    text = json.dumps(envelope, indent=2, ensure_ascii=False) + "\n"
    JSON.write_text(text, encoding="utf-8")
    feed_name = feed["data"][0]["name"]
    print("wrote", JSON)
    print("allow-list sync collection:", feed_name, "| target:", ALLOW_LIST_MODULE, "| fixes:", ", ".join(applied))


if __name__ == "__main__":
    main(sys.argv[1:])
