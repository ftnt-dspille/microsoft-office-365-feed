# Microsoft Office 365 Feed v2 - FortiSOAR connector

Microsoft Office 365 endpoint feed (public, anonymous). Fetches IP and URL endpoints by region and
service area, incremental pulls by feed version, and a read-only `execute_api_request` limited to the
public endpoints feed. Data ingestion is an allow-list sync (Microsoft's own endpoints), not threat intelligence.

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

## Use-case playbooks

- **Is this address Microsoft 365**: give it an IP address, host name or URL from an alert. It compares the address with every
  published range or name and says which service it belongs to, before anyone blocks it. Text that is no address is refused.
  A match means the address is Microsoft's, not that the traffic is harmless. Names with a wildcard in the middle are not matched.
- **Incremental indicator pull** and **Reachability probe**: a pull that stops when the list has not changed, and a check that
  the feed answers.

No permission or sign-in is needed. The first playbook ran on a FortiSOAR box against recorded feed answers.

## Allow-list sync

**Read this first: the sync writes an allow-list, not threat intelligence.** The Office 365 endpoints list is
Microsoft's own allow-list of its service IP addresses and URLs. The sync writes each entry to the
`allow_list_entry` module so other playbooks can check an address or URL before they block it. Those entries
are not malicious. Do not write them to `threat_intel_feeds` or `indicators`: the sync never does, and a
threat-intel match would flag Microsoft services as malicious.

**Target module.** No FortiSOAR stock module is an allow or reference list. The stock modules that hold IP and
URL records (`threat_intel_feeds`, `indicators`) are threat-intelligence modules, so neither fits. The sync
therefore targets `allow_list_entry`, a custom module that is not in the stock schema. Create it on the box
before the sync runs (provision_module, or the module builder). Until it exists, the Create step fails. This is
not yet verified on a box.

The sync is generated as the ingestion collection `Sample - Allow-List Sync - <label> - <version>`:

- **Get Allow-List Entries**: a manual, on-demand read of the endpoints (diagnostic).
- **> Microsoft Office 365 Feed (v2) > Allow-List Sync > Fetch and Create**: the child workflow. It fetches the whole
  feed (limit 0) since the last pull, or returns sample rows when the mapping preview runs (`env_setup`), then
  upserts one `allow_list_entry` record per value. Source is the connector label, sourceId and value are the
  endpoint, type is IP or URL, and serviceArea is the service area.
- **Microsoft Office 365 Feed (v2) > Allow-List Sync > Ingest**: the scheduled orchestrator. It keeps one
  LastPullTime global variable per install, passes it to Fetch and Create, and moves it on after every run.

The sync has no configuration: the ingestion wizard asks for nothing. Region and services stay in the connector
configuration.

Playbooks that use the list check `allow_list_entry` by value before they block an address or URL. Scope any
block rule so Microsoft services are excluded.

Known limits:
- The feed version is one day (yyyymmddnn). The up-to-date check compares that day, so a second update on the
  same day can be missed until the next day's version. The live proof does not cover this case.
- The collection has been generated and validated offline (feed-ingest ruleset, no fail-level issues). It has
  not been run on a box, and `allow_list_entry` has not been created on one. Live results are in the local
  evidence file, not in this repository.
- The feed-ingest validator warns that the connector has no ThreatIntel tag, and that the Configuration step has
  no threat maps. Both warnings are expected for an allow-list sync and are not failures.
- Upgrading from 2.0.2: the 2.0.2 sync wrote threat_intel_feeds records for these endpoints. They stay on the box
  after the upgrade. Remove them by hand (filter threat_intel_feeds by source = the connector label). The
  2.0.3 sync does not remove them.

Regenerate the collection after changing info.json (the use-case collection is rebuilt too):

`PYTHONPATH=<fsr-playbook-framework tooling>:<pyfsr src> python3 playbooks/build.py`

The build calls `fsrpb generate-recipe --kind threat-feed` (the generator's shape), retargets the collection to
`allow_list_entry`, and calls `fsrpb validate-ingestion --rulesets feed-ingest`. It fails if any step writes
threat_intel_feeds or indicators,
pins the connector steps to info.json's version with the box default configuration, and writes
`playbooks/playbooks.json`, the only compiled output. Set `FSRPB_BIN` if fsrpb is not on PATH. The
use-case collection needs the catalog copy `.cache/fsr_reference_159.db`.

Setup and live proof, against one box (`<alias>` is the pyfsr registry name):

1. `make ingestion-setup INSTANCE=<alias>`: creates the ingestion wizard for the configuration, with the
   schedule disabled. Idempotent.
2. `make ingestion INSTANCE=<alias>`: runs the wizard's own ingest path and checks the first pull (C1), an
   unchanged re-pull (C2), the mapping preview (C4) and the in-place update (C3, not live testable: the public
   feed cannot be changed on demand). Writes the evidence file to `scratch/ingestion-evidence.json`.
   It creates allow-list records (`allow_list_entry`) on the box. Remove them when the proof is done.
