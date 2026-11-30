#!/usr/bin/env python3
"""Set up the Data Ingestion Wizard for the connector on one box, with the schedule left DISABLED.

The wizard's writes (the per-configuration collection, the cloned playbooks, the periodic task and the
data-import record) come from pyfsr's ensure_ingestion: idempotent, so a second run changes nothing.
The schedule is created disabled. Enable it in the Data Ingestion screen when a poller is wanted.

Usage (through make): make ingestion-setup INSTANCE=<alias>
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import live_common as lc  # noqa: E402

CRON = "0 */6 * * *"  # the cadence once enabled; the schedule is created disabled


def _pinned_step_versions(status) -> set[str]:
    """Connector versions pinned in the deployed ingestion workflows' steps."""
    versions: set[str] = set()
    playbooks = getattr(status, "playbooks", None)
    for key in ("fetch", "create", "ingest"):
        wf = getattr(playbooks, key, None)
        for step in getattr(wf, "steps", None) or []:
            args = step.get("arguments") if isinstance(step, dict) else getattr(step, "arguments", None)
            if isinstance(args, dict) and args.get("version"):
                versions.add(str(args["version"]))
    return versions


def main() -> int:
    c = lc.client()
    result = c.connectors.ensure_ingestion(lc.CONNECTOR, config=lc.config_name(), cron=CRON, enabled=False)
    status = c.connectors.ingestion_status(lc.CONNECTOR, config=lc.config_name(), live_schedule=True)
    # Version drift: the deployed workflows pin the connector version they were cloned at.
    # A connector upgrade does not re-clone them, so re-run the wizard (reuse_existing=False)
    # when the pins no longer match the installed version.
    installed = c.connectors.resolve_version(lc.CONNECTOR)
    pinned = _pinned_step_versions(status)
    if status.configured and installed and pinned and installed not in pinned:
        print(f"redeploying: pinned {sorted(pinned)} != installed {installed}")
        result = c.connectors.data_ingest_wizard(
            lc.CONNECTOR, config=lc.config_name(), cron=CRON, enabled=False, reuse_existing=False
        )
        status = c.connectors.ingestion_status(lc.CONNECTOR, config=lc.config_name(), live_schedule=True)
    print(f"existed={result.existed} configured={status.configured} schedule_enabled={status.schedule_enabled}")
    return 0 if status.configured and status.schedule_enabled is False else 1


if __name__ == "__main__":
    raise SystemExit(main())
