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
   calls (33 tests).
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
