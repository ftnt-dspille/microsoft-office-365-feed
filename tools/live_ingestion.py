#!/usr/bin/env python3
"""Live proof for the allow-list sync: Office 365 endpoints become allow_list_entries records.

The endpoints are Microsoft's own allow-list, not threat intelligence. This checks that the sync writes
them to the allow-list module and nowhere else (never threat_intel_feeds or indicators).

Runs the wizard's own ingest path on one box (trigger_ingestion, the Trigger Ingestion Now button) and
checks the outcome against the connector's fetch_indicator and the allow_list_entries module:

  C1 first pull       every endpoint the feed returns for the window becomes one allow_list_entries
                      record (source = the connector label, sourceId = the value), no duplicates, and
                      the last-pull watermark advances. Needs a cold start (no watermark, or one the feed
                      has not overtaken); otherwise the check is reported as blocked, not failed.
  C2 re-pull          the connector reports up to date for the watermark, the ingest creates no records
                      and the watermark still advances.
  C3 not live testable  the public feed cannot be changed on demand, so no in-place update can be forced.
                      Recorded in the evidence file as not_live_testable; nothing is run.
  C4 mapping preview  the Fetch and Create workflow runs with request.env_setup: Return Sample runs,
                      Create Record is skipped, no allow-list records are written and the watermark does
                      not move.
                      UNVERIFIED: the preview is triggered on the child workflow directly; whether a
                      reference-start workflow accepts a direct notrigger run is not yet proven.

Nothing is printed except counts, statuses and timestamps. The schedule is never enabled here.

Environment:
  PYFSR_INSTANCE  pyfsr instance alias of the FortiSOAR box (required)
  LIVE_CONFIG     connector configuration name (default "Office 365 Feed Lab")
  LIVE_INGEST_EVIDENCE  local evidence file (default scratch/ingestion-evidence.json, gitignored)

Run through make: make ingestion INSTANCE=<alias>
"""
from __future__ import annotations

import json
import os
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(Path(__file__).resolve().parent))

import live_common as lc  # noqa: E402

OK_RUN = {"Succeeded", "finished"}
ALLOW_LIST_MODULE = "allow_list_entries"  # the custom module the sync writes; never threat_intel_feeds
FETCH_WF = "> Microsoft Office 365 Feed (v2) > Allow-List Sync > Fetch and Create"
INGEST_WF = "Microsoft Office 365 Feed (v2) > Allow-List Sync > Ingest"
WAIT_S = 900
EVIDENCE = Path(os.environ.get("LIVE_INGEST_EVIDENCE") or REPO / "scratch" / "ingestion-evidence.json")


def _parse(stamp: str | None):
    if not stamp:
        return None
    text = str(stamp).strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    parsed = datetime.fromisoformat(text)
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class Harness:
    def __init__(self, client):
        self.c = client
        self.config = lc.config_name()
        self.version = self.c.connectors.resolve_version(lc.CONNECTOR)
        status = self.c.connectors.ingestion_status(lc.CONNECTOR, config=self.config, live_schedule=True)
        if not status.configured:
            raise SystemExit("ingestion is not set up for this configuration: run make ingestion-setup first")
        self.status = status
        self.ingest_uuid = status.playbooks.ingest.uuid
        self.fetch_uuid = status.playbooks.fetch.uuid
        self.evidence: dict = {"connector": lc.CONNECTOR, "version": self.version, "config": self.config,
                               "schedule_enabled_before": status.schedule_enabled,
                               "started": _now(), "checks": [], "runs": []}

    # --- reads -----------------------------------------------------------------------------------
    def fetch(self, last_pull_time: str | None) -> dict:
        """The connector's own fetch_indicator for the window, IPs and URLs, no limit."""
        params = {"indicator_type": "Both", "limit": 0}
        if last_pull_time:
            params["last_pull_time"] = last_pull_time
        out = self.c.connectors.execute(lc.CONNECTOR, "fetch_indicator", version=self.version,
                                        config=self.config, params=params)
        status = str(getattr(out, "status", None) or "Success").lower()
        if status != "success":
            raise SystemExit(f"fetch_indicator refused: {getattr(out, 'message', None) or status}")
        return getattr(out, "data", out)

    def watermark(self) -> str | None:
        """The per-install LastPullTime global variable (the wizard creates exactly one)."""
        for var in self.c.wf_tools.dynamic_variables():
            if str(var.get("name", "")).startswith(lc.MACRO_STEM):
                return var.get("value")
        return None

    def records(self) -> list[dict]:
        """Every allow_list_entries record this connector's sync writes."""
        resp = self.c.get(f"/api/3/{ALLOW_LIST_MODULE}", params={"source": lc.LABEL, "$limit": 10000})
        total = int(resp.get("hydra:totalItems") or 0)
        members = resp.get("hydra:member") or []
        if total > len(members):
            raise SystemExit(f"more than {len(members)} records from {lc.LABEL}: page the read in the harness")
        return [r for r in members if r.get("source") == lc.LABEL]

    @staticmethod
    def by_source_id(rows: list[dict]) -> dict[str, list[dict]]:
        out: dict[str, list[dict]] = {}
        for r in rows:
            out.setdefault(str(r.get("sourceId")), []).append(r)
        return out

    # --- writes ------------------------------------------------------------------------------------
    def trigger_and_wait(self, label: str) -> dict:
        started = time.time()
        task = self.c.connectors.trigger_ingestion(lc.CONNECTOR, config=self.config)
        task_id = task.get("task_id") if isinstance(task, dict) else getattr(task, "task_id", None)
        node = self.c.playbooks.wait_for_task(task_id, timeout=WAIT_S, poll_interval=5)
        rec = {"label": label, "task_id": task_id, "status": getattr(node, "status", None),
               "seconds": round(time.time() - started, 1)}
        self.evidence["runs"].append(rec)
        return rec

    def check(self, name: str, ok: bool, **detail) -> None:
        row = {"check": name, "ok": bool(ok), **detail}
        self.evidence["checks"].append(row)
        print(("PASS " if ok else "FAIL ") + name + " " + json.dumps(detail, default=str, sort_keys=True))

    def blocked(self, name: str, reason: str, **detail) -> None:
        row = {"check": name, "ok": None, "blocked": reason, **detail}
        self.evidence["checks"].append(row)
        print("BLOCKED " + name + " " + reason)

    # --- checks ------------------------------------------------------------------------------------
    def run(self) -> int:
        st = self.c.connectors.ingestion_status(lc.CONNECTOR, config=self.config, live_schedule=True)
        self.check("preflight: schedule is disabled", st.schedule_enabled is False and st.configured,
                   version=self.version, configured=st.configured, schedule_enabled=st.schedule_enabled)

        wm0 = self.watermark()
        expected1 = self.fetch(wm0)
        before = self.records()
        if expected1.get("up_to_date"):
            self.blocked("C1 first pull", "watermark already current: clear the LastPullTime global variable "
                         "for a cold first pull, then run again", watermark_before=wm0)
        else:
            values1 = {i["value"] for i in expected1.get("indicators", [])}
            r1 = self.trigger_and_wait("pull")
            after1 = self.records()
            by1 = self.by_source_id(after1)
            wm1 = self.watermark()
            dups = sum(1 for v in by1.values() if len(v) > 1)
            self.check("C1 first pull creates one record per endpoint and moves the watermark",
                       r1["status"] in OK_RUN and values1 <= set(by1) and dups == 0
                       and _parse(wm1) is not None and (_parse(wm0) is None or _parse(wm1) > _parse(wm0)),
                       run=r1["task_id"], run_status=r1["status"], endpoints_in_feed=len(values1),
                       records_before=len(before), records_after=len(after1),
                       duplicate_source_ids=dups, watermark_before=wm0, watermark_after=wm1)

        # C2: the watermark from the last pull; the feed should be current for it
        wm2_in = self.watermark()
        again = self.fetch(wm2_in)
        n_before = len(self.records())
        r2 = self.trigger_and_wait("re-pull")
        n_after = len(self.records())
        wm2 = self.watermark()
        self.check("C2 re-pull with an unchanged feed is up to date, creates nothing, moves the watermark",
                   r2["status"] in OK_RUN and bool(again.get("up_to_date")) and n_after == n_before
                   and _parse(wm2) is not None and (_parse(wm2_in) is None or _parse(wm2) > _parse(wm2_in)),
                   run=r2["task_id"], run_status=r2["status"], connector_up_to_date=again.get("up_to_date"),
                   records_before=n_before, records_after=n_after,
                   watermark_before=wm2_in, watermark_after=wm2)

        self.blocked("C3 in-place update", "not live testable: the public feed cannot be changed on demand",
                     reason_code="not_live_testable")

        self.check_preview(wm2)

        self.evidence["finished"] = _now()
        EVIDENCE.parent.mkdir(parents=True, exist_ok=True)
        EVIDENCE.write_text(json.dumps(self.evidence, indent=2, default=str))
        print(f"evidence: {EVIDENCE}")
        failed = [c["check"] for c in self.evidence["checks"] if c.get("ok") is False]
        return 1 if failed else 0

    def check_preview(self, wm_before) -> None:
        """C4: env_setup on the Fetch and Create workflow (UNVERIFIED trigger path, see module docstring)."""
        before = len(self.records())
        resp = self.c.post(f"/api/triggers/1/notrigger/{self.fetch_uuid}", data={"request": {"env_setup": True}})
        tid = resp.get("task_id") or (resp.get("task_ids") or [None])[0]
        node = self.c.playbooks.wait(tid, timeout=WAIT_S, interval=5)
        tree = self.c.playbooks.run_tree(tid)
        status = getattr(node, "status", None) or getattr(tree, "status", None)
        steps = {}
        try:
            steps = self.c.playbooks.run_env(str(tree.pk)).steps
        except Exception:  # noqa: BLE001 - step results need debug logging; the names still come back
            steps = {}
        sample = steps.get("Return Sample Data")
        create = steps.get("Create Record")
        create_status = create.status if create else "not run"
        after = len(self.records())
        wm_after = self.watermark()
        self.check("C4 mapping preview returns a sample, skips Create Record, writes nothing",
                   status in OK_RUN and sample is not None and create_status in ("not run", "skipped")
                   and after == before and wm_after == wm_before,
                   run=tid, run_status=status, sample_step_seen=sample is not None,
                   create_record_step=create_status, records_before=before, records_after=after,
                   watermark_before=wm_before, watermark_after=wm_after, steps_seen=sorted(steps))


def main() -> int:
    if not os.environ.get("PYFSR_INSTANCE"):
        print("set PYFSR_INSTANCE to the box alias", file=sys.stderr)
        return 2
    return Harness(lc.client()).run()


if __name__ == "__main__":
    raise SystemExit(main())
