#!/usr/bin/env python3
"""Build playbooks/playbooks.json: the single compiled output for this connector.

It holds two workflow collections in one FortiSOAR import envelope:

- the use-case collection, compiled from playbooks/playbooks.yaml (validate, then compile);
- the threat-feed ingestion collection (Get Indicators, the Fetch and Create child and the
  Ingest orchestrator), generated from info.json by `fsrpb generate-recipe --kind threat-feed`,
  corrected for this connector (FEED_FIXES) and validated against the feed-ingest ruleset.

Both collections are pinned to info.json's version and to the box's default configuration
(no configuration UUID is written).

IMPORTANT: the feed collection reads Microsoft's public Office 365 endpoints list, which is an
allow-list of Microsoft's own addresses, not a malicious-indicator feed. Ingesting it marks
Microsoft infrastructure as threat indicators (see README, "Data ingestion").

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

FEED_COLLECTION_PREFIX = "Sample - "

# The feed's own sample rows for the mapping preview (env_setup). Shaped like fetch_indicator output.
FEED_SAMPLE = [
    {"value": "13.107.6.0/24", "type": "IP", "serviceArea": "Exchange"},
    {"value": "outlook.office365.com", "type": "URL", "serviceArea": "Exchange"},
]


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


# --- threat-feed ingestion collection ---------------------------------------------------------

def generate_feed(tmp: Path) -> dict:
    out = tmp / "feed-generated.json"
    subprocess.run([fsrpb_bin(), "generate-recipe", "--kind", "threat-feed", "--info-json", str(INFO),
                    "--skip-prechecks", "-o", str(out)], check=True)
    return json.loads(out.read_text(encoding="utf-8"))


def _is_fetch_and_create(wf: dict) -> bool:
    return {"fetch", "create"} <= set(wf.get("recordTags") or [])


def fix_feed(feed: dict) -> list[str]:
    """Corrections to the generator's output that this connector needs. Each one fails loudly if its
    step is missing, so a generator change cannot silently skip a fix.

    1. Build Feed List read vars.steps.Fetch_Indicators.indicators. The connector step's output sits
       under .data (the same convention the use-case playbooks use), so the list was always empty.
    2. The resource's typeOfFeed looked up the picklist map with the connector's upper-case type
       (IP, URL) against lower-case keys (ip, url). Lower-case it first.
    3. The Fetch Indicators param limit came from the operation default (10), which would cap every
       scheduled ingestion at 10 indicators. Ingestion takes the whole feed: limit 0.
    4. The mapping preview sample used the generator's placeholder rows; use feed-shaped rows.
    """
    applied = []
    for wf in feed["data"][0]["workflows"]:
        if not _is_fetch_and_create(wf):
            continue
        steps = {s["name"]: s for s in wf["steps"]}
        steps["Build Feed List"]["arguments"]["data"] = (
            "{{ vars.steps.Fetch_Indicators.data.indicators | default([]) }}")
        applied.append("build-feed-list")
        resource = steps["Create Record"]["arguments"]["resource"]
        resource["typeOfFeed"] = "{{ vars.item.type | lower | resolveRange(vars.type_of_feed_map) }}"
        applied.append("type-of-feed-lower")
        params = steps["Fetch Indicators"]["arguments"]["params"]
        if "limit" not in params:
            raise SystemExit("generator output has no limit param on Fetch Indicators; review FEED_FIXES")
        params["limit"] = 0
        applied.append("ingest-all-limit")
        steps["Return Sample Data"]["arguments"]["data"] = json.dumps(FEED_SAMPLE, indent=2)
        applied.append("feed-shaped-sample")
    if len(applied) != 4:
        raise SystemExit("expected the Fetch and Create workflow once; generator output changed")
    return applied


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
        applied = fix_feed(feed)
        validate_feed(feed, tmp)
        envelope = merge(use_cases, feed)
        pin_and_clear_config(envelope["data"], name, version)
        zero_compile_times(envelope)
    text = json.dumps(envelope, indent=2, ensure_ascii=False) + "\n"
    JSON.write_text(text, encoding="utf-8")
    feed_name = feed["data"][0]["name"]
    print("wrote", JSON)
    print("feed collection:", feed_name, "| fixes:", ", ".join(applied))


if __name__ == "__main__":
    main(sys.argv[1:])
