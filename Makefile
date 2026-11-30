# Test, seed and live targets for microsoft-office-365-feed-v2.
#   make test                     offline pytest with a coverage gate (no network)
#   make seed                     nothing to seed: the feed is public and anonymous
#   make live INSTANCE=<alias>    live run on one FortiSOAR box (instance is required)
#   make ingestion-setup INSTANCE=<alias>  set up the Data Ingestion wizard (schedule left DISABLED)
#   make ingestion INSTANCE=<alias>       live proof of the allow-list sync (writes allow_list_entries records, not threat intel)
# Setup: see README "Setting up a test environment".

VENV ?= .venv
PY ?= python3
PYTHON := $(VENV)/bin/python
PYFSR ?= pyfsr
COV_MIN ?= 80
INSTANCE ?=
LIVE_ENV ?=
# LIVE_ENV is an envrun file (never sourced); empty means the process env already has the vars.
ENVRUN := $(if $(LIVE_ENV),envrun $(LIVE_ENV) --,)

.PHONY: setup test seed live ingestion-setup ingestion

setup: $(VENV)/.installed

$(VENV)/.installed: requirements.txt
	$(PY) -m venv $(VENV)
	$(VENV)/bin/pip install -q -r requirements.txt pytest pytest-cov pydantic pyyaml $(PYFSR)
	@touch $@

test: setup
	$(PYTHON) -m pytest -q tests --cov --cov-config=.coveragerc --cov-report=term --cov-fail-under=$(COV_MIN)

seed: setup
	@echo "nothing to seed: the Office 365 endpoint feed is public and needs no tenant or credentials"

live: setup
	@test -n "$(INSTANCE)" || { echo "usage: make live INSTANCE=<pyfsr-alias>" >&2; exit 2; }
	$(ENVRUN) $(PYTHON) -m pyfsr.connector_live --instance $(INSTANCE)

ingestion-setup: setup
	@test -n "$(INSTANCE)" || { echo "usage: make ingestion-setup INSTANCE=<pyfsr-alias>" >&2; exit 2; }
	env PYFSR_INSTANCE=$(INSTANCE) $(PYTHON) tools/ingestion_setup.py

ingestion: setup
	@test -n "$(INSTANCE)" || { echo "usage: make ingestion INSTANCE=<pyfsr-alias>" >&2; exit 2; }
	env PYFSR_INSTANCE=$(INSTANCE) $(PYTHON) tools/live_ingestion.py
