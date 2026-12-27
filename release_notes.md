# Microsoft Office 365 Feed v2 release notes

## 2.0.6

- New playbook "Office 365 feed - Is this address Microsoft 365": compares an IP address, host name or URL with the published ranges and names, and says which service it belongs to.
- Not proven live: the new playbook ran on a FortiSOAR box against recorded feed answers.

## 2.0.5

- The feed host can be pointed at a mock server for demos and tests. With the default host nothing changes.

## 2.0.4

- The allow-list module is renamed `allow_list_entries` → `allow_list_entry` (label "Allow List Entry" unchanged in meaning). A module type ending in a plural word trips a FortiSOAR table-naming inconsistency: the module builder creates `<type>_team`-style relations from the underscore-stripped plural (`allowlistentries_team`) while the data-ingestion write path derives the singular form (`allowlistentry_team`), so every bulk Create Record failed with `relation "allowlistentry_team" does not exist`. The singular type name makes both paths agree. On a box that already created the old module, delete it (and drop its leftover `allow_list_entries`/`allowlistentries_*` relations if the delete publish was interrupted) before upgrading.

## 2.0.3

- Data ingestion is an allow-list sync, not threat intelligence. The collection writes Microsoft's Office 365 endpoints (Microsoft's own service IPs and URLs) to `allow_list_entry`, so other playbooks can skip blocking them. It no longer writes to `threat_intel_feeds`; the build refuses any envelope that targets `threat_intel_feeds` or `indicators`.
- `allow_list_entry` is a custom module. No FortiSOAR stock module is an allow or reference list. Create it on the box before the sync runs; until then the Create step fails. Not yet verified on a box.
- Collection renamed `Sample - Allow-List Sync - <label> - <version>`; workflows are Get Allow-List Entries, `> ... > Allow-List Sync > Fetch and Create` and `... > Allow-List Sync > Ingest`. Tag `ThreatIntel` is replaced by `AllowList`; ingestion preferences name `allow_list_entry`.
- The threat-intel ingestion configuration (Reputation, TLP, Confidence, Maximum Age) is removed. The ingestion wizard asks for nothing.
- Upgrade note: records the 2.0.2 sync wrote to `threat_intel_feeds` stay on the box. Remove them by hand (filter by source).
- Unchanged: the fetch, the per-install LastPullTime watermark, and the build fixes (item path, picklist case, limit 0 for scheduled ingest, feed-shaped preview rows).

## 2.0.2

- Data ingestion: a threat-feed collection (Get Indicators, the Fetch and Create child, the Ingest orchestrator) writes the endpoints into threat_intel_feeds. Configuration: Reputation (default Good), TLP (White), Confidence (75), Maximum Age in days (30). The feed is Microsoft's allow-list, not a threat feed: read the caveat in the README ("Data ingestion") before enabling it.
- Fix: the feed version is compared by its UTC day. The update counter in the version (yyyymmddnn) was read as an hour, which raised above 23.
- Fix: last_pull_time accepts ISO 8601 with an offset and microseconds, the form the ingestion writes back; a value without an offset is read as UTC.

## 2.0.1

- Fetch Indicator: Indicator Type defaults to Both (the connector default), Limit defaults to 10 and is a number, and every parameter has a description and tooltip. Region and services stay in the connector configuration; no playbook changes.

## 2.0.0

Rebuild of the 1.0.0 stock connector to the v2 quality bar.

- Pydantic models for both operations (`typed/models.py`, `OPERATION_MODELS`).
- New `execute_api_request` (read-only, public endpoints feed only, /version and /endpoints paths; no auth, because the feed is anonymous).
- Fixes from 1.0.0: `urlparse`/`parse_qs` were not imported, so the 400 fallback raised NameError; mutable default argument; a region with no published version raised IndexError; `verify_ssl` defaulted to False in code but True in the config.
- Operations accept the platform's `env` keyword.
- Offline suite against a loopback fake of the feed, with live captures and synthetic 401/403/429 mocks (marked `provenance: synthetic`).
- Two use-case playbooks: incremental indicator pull (up-to-date branch) and reachability probe (status branch).
