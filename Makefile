# Test, seed and live targets for microsoft-office-365-feed-v2.
#   make test                     offline pytest with a coverage gate (no network)
#   make seed                     nothing to seed: the feed is public and anonymous
#   make live INSTANCE=<alias>    live run on one FortiSOAR box (instance is required)
# Setup: see README "Setting up a test environment".

VENV ?= .venv
PY ?= python3
PYTHON := $(VENV)/bin/python
PYFSR ?= pyfsr
COV_MIN ?= 80
INSTANCE ?=
LIVE_ENV ?=

.PHONY: setup test seed live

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
	$(LIVE_ENV) $(PYTHON) -m pyfsr.connector_live --instance $(INSTANCE)
