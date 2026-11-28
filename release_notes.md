# Microsoft Office 365 Feed v2 release notes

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
