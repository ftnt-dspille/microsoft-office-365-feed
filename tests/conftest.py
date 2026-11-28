"""Offline fixtures for the Microsoft Office 365 feed connector (v2).

- Stubs the FortiSOAR connector SDK modules the connector imports.
- Registers the repo root as the importable package ``office365_feed_v2``.
- Starts tests/fake_feed.py on a loopback port and points constant.FEED_BASE at
  it. Every request goes over real HTTP; responses come from mocks/.
"""
from __future__ import annotations

import importlib.util
import logging
import sys
import types
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(Path(__file__).resolve().parent))


class ConnectorError(Exception):
    pass


def get_logger(name):
    return logging.getLogger(name)


class Connector:  # minimal SDK stand-in
    pass


for name, attrs in {
    "connectors": {},
    "connectors.core": {},
    "connectors.core.connector": {"ConnectorError": ConnectorError, "get_logger": get_logger, "Connector": Connector},
}.items():
    mod = types.ModuleType(name)
    mod.__dict__.update(attrs)
    sys.modules.setdefault(name, mod)


def _load_package():
    pkg = types.ModuleType("office365_feed_v2")
    pkg.__path__ = [str(REPO)]
    sys.modules["office365_feed_v2"] = pkg


_load_package()


@pytest.fixture(scope="session")
def feed_server():
    from fake_feed import start
    server, base = start(REPO)
    from office365_feed_v2 import constant
    old = constant.FEED_BASE
    constant.FEED_BASE = base
    yield server
    constant.FEED_BASE = old
    server.shutdown()


@pytest.fixture
def cfg():
    return {"regions": "Worldwide", "services": "All", "verify_ssl": False}
