"""Build mocks/ from raw live captures (taken through the installed connector on 159).

Live mocks: the captured connector result, with the per-request ClientRequestId
normalised and long endpoint lists trimmed to the first 3 entries (``trimmed``
recorded in the mock). Synthetic mocks: statuses this anonymous feed cannot
produce (401/403/429), built from the feed's documented error shape and marked
``provenance: synthetic``.

Usage: python tools/build_mocks.py <captures_dir>
"""
import json
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
CID = re.compile(r"ClientRequestId=[0-9a-fA-F-]{36}")
VERSION = "2.0.0"


def norm(obj):
    if isinstance(obj, str):
        return CID.sub("ClientRequestId=<normalised>", obj)
    if isinstance(obj, list):
        return [norm(x) for x in obj]
    if isinstance(obj, dict):
        return {k: norm(v) for k, v in obj.items()}
    return obj


def trim(data, limit=3):
    if isinstance(data, dict) and isinstance(data.get("body"), list) and len(data["body"]) > limit:
        b = dict(data)
        b["body"] = data["body"][:limit]
        return b, True
    return data, False


def write(path, doc):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(doc, indent=2, ensure_ascii=False) + "\n")


def main(cap_dir):
    cap = Path(cap_dir)
    for src in sorted(cap.glob("*.json")):
        raw = json.loads(src.read_text())
        tag = src.stem
        if not raw.get("ok"):
            # Connector-side validation error (not an HTTP status): keep the real message.
            doc = {"provenance": "live", "connector_version": VERSION, "operation": raw["op"],
                   "params": raw["params"], "error": {"kind": "connector_validation", "message": raw["error"].split("  Connector ::")[0]}}
            write(HERE / "mocks/live" / f"{tag}.json", doc)
            continue
        data = raw["data"]
        trimmed = False
        if raw["op"] == "execute_api_request" and isinstance(data, dict) and data.get("status_code", 0) >= 400:
            doc = {"provenance": "live", "connector_version": VERSION, "operation": raw["op"],
                   "params": raw["params"],
                   "error": {"kind": "http", "status": data["status_code"], "body": data["body"]}}
        else:
            data, trimmed = trim(norm(data)) if raw["op"] == "execute_api_request" else (norm(data), False)
            if raw["op"] == "fetch_indicator" and isinstance(data, dict) and isinstance(data.get("indicators"), list):
                trimmed = trimmed or len(data["indicators"]) > 0
            doc = {"provenance": "live", "connector_version": VERSION, "operation": raw["op"],
                   "params": raw["params"], "result": data, "trimmed": trimmed}
        write(HERE / "mocks/live" / f"{tag}.json", doc)
    # Synthetic: statuses the anonymous public feed cannot return.
    for status, msg in ((401, "Unauthorized"), (403, "Forbidden"), (429, "Too Many Requests")):
        doc = {"provenance": "synthetic", "connector_version": VERSION, "operation": "execute_api_request",
               "params": {"endpoint": "/version/Worldwide"},
               "basis": "Feed is anonymous and rate-limited by the CDN; no live capture reproduces %d. Shape follows the connector's HTTP-error mapping." % status,
               "error": {"kind": "http", "status": status, "body": msg}}
        write(HERE / "mocks/synthetic" / f"execute_api_request_error_{status}.json", doc)
    print("mocks written")


if __name__ == "__main__":
    main(sys.argv[1])
