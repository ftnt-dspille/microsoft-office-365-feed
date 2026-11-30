# Microsoft Office 365 Feed v2 - FortiSOAR connector

Microsoft Office 365 endpoint feed (public, anonymous). Fetches IP and URL indicators by region and
service area, incremental pulls by feed version, and a read-only `execute_api_request` limited to the
public endpoints feed.

## Setting up a test environment

1. No tenant, licence or app registration is needed. The feed is Microsoft's public endpoint service,
   and the connector calls it without credentials.
2. Create a connector configuration on the FortiSOAR box. Set Regions to `Worldwide`, Services to
   `Common` (or `All`) and leave Verify SSL on. There are no credential fields to fill.
3. Offline tests, from the repository root:
   `python3 -m venv .venv && .venv/bin/pip install -r requirements.txt pytest pydantic pyyaml`, then
   `.venv/bin/python -m pytest -q tests`. The suite runs against a local fake feed and makes no network
   calls.
4. Live runs: install the packaged connector on the box, run Health Check, then run `fetch_indicator`
   for IPs and for URLs. Playbooks are in `playbooks/playbooks.yaml`; compile them with
   `python3 playbooks/build.py`, then run each branch on the box.
5. Known limits: the feed is public, so no 401 or 403 response can be produced live. The 401 and 429
   mocks are synthetic and labelled as such in `mocks/`.

### Make targets

- `make test`: offline suite with the coverage gate (`COV_MIN`, default 80). No network.
- `make seed`: nothing to seed for this feed.
- `make live INSTANCE=<alias>`: install the staged connector if the box does not serve it yet, compile
  `playbooks/playbooks.yaml` with `fsrpb`, deploy the collection, and run every operation and branch in
  `live.yaml`. Writes `docs/live-record.json`. Needs `pyfsr` with the live harness (`PYFSR=...` to point the
  venv at a local build, e.g. `PYFSR=-e../../pyfsr`); the box alias is the pyfsr registry name.

## Data ingestion

Version 2.0.2 ships a threat-feed ingestion collection. It reads the same public endpoints list and writes
each IP and URL entry to `threat_intel_feeds` through Ingest Bulk Feed.

- **Get Indicators**: a manual, on-demand read of the feed (diagnostic).
- **> Microsoft Office 365 Feed (v2) > Fetch and Create**: the child workflow. It fetches the whole feed
  (limit 0) since the last pull, or returns sample rows when the mapping preview runs (`env_setup`), then creates
  one record per value. Source is the connector label, sourceId and value are the endpoint, typeOfFeed comes
  from the type (IP or URL), and TLP, reputation, confidence and expiry come from the configuration.
- **Microsoft Office 365 Feed (v2) > Ingest**: the scheduled orchestrator. It keeps one LastPullTime global
  variable per install, passes it to Fetch and Create, and moves it on after every run.

Configuration (the ingestion wizard): Reputation (default Good), TLP (default White), Confidence (75),
Maximum Age in days (30, sets the expiry).

**Caveat: these are not malicious indicators.** The Office 365 endpoints list is Microsoft's allow-list of
its own service addresses and URLs. Ingesting it as threat intelligence marks Microsoft's infrastructure as
indicators. Any rule or enrichment that matches threat intelligence will then flag Microsoft services as
suspicious, which causes false positives. Keep Reputation at Good, use it only where that is acceptable, and
scope the matching rules so Microsoft services are not blocked or alerted on.

Known limits:
- The feed version is one day (yyyymmddnn). The up-to-date check compares that day, so a second update on the
  same day can be missed until the next day's version. The live proof does not cover this case.
- The collection has been generated and validated offline (feed-ingest ruleset, no fail-level issues). It has
  not been run on a box. Live results are in the local evidence file, not in this repository.

Regenerate the collection after changing info.json (the use-case collection is rebuilt too):

`PYTHONPATH=<fsr-playbook-framework tooling>:<pyfsr src> python3 playbooks/build.py`

The build calls `fsrpb generate-recipe --kind threat-feed` and `fsrpb validate-ingestion --rulesets feed-ingest`,
pins the connector steps to info.json's version with the box default configuration, and writes
`playbooks/playbooks.json`, the only compiled output. Set `FSRPB_BIN` if fsrpb is not on PATH. The
use-case collection needs the catalog copy `.cache/fsr_reference_159.db`.

Setup and live proof, against one box (`<alias>` is the pyfsr registry name):

1. `make ingestion-setup INSTANCE=<alias>`: creates the ingestion wizard for the configuration, with the
   schedule disabled. Idempotent.
2. `make ingestion INSTANCE=<alias>`: runs the wizard's own ingest path and checks the first pull (C1), an
   unchanged re-pull (C2), the mapping preview (C4) and the in-place update (C3, not live testable: the public
   feed cannot be changed on demand). Writes the evidence file to `scratch/ingestion-evidence.json`.
   It creates real threat indicators on the box. Remove them from the box when the proof is done.
