"""Offline suite for the Microsoft Office 365 feed connector (v2).

Runs against the loopback fake in fake_feed.py. Covers every operation, the
stock 400 fallback (a NameError in 1.0.0), dedupe, limit, incremental pulls,
error mapping and the path guard, plus the pydantic contract over every mock.
"""
import json
from pathlib import Path

import pytest
import requests

from office365_feed_v2 import constant, operations
from office365_feed_v2.typed.models import (
    ExecuteApiRequestOut, FetchIndicatorOut, FetchIndicatorUpToDate, OPERATION_MODELS,
)
import fake_feed
from connectors.core.connector import ConnectorError

REPO = Path(__file__).resolve().parent.parent


def mock(path):
    return json.loads((REPO / path).read_text())


def all_mock_files():
    return sorted((REPO / "mocks").glob("*/*.json"))


def expected_all_values(kind):
    body = mock("mocks/live/execute_endpoints_worldwide_all.json")["result"]["body"]
    vals = []
    for e in body:
        if kind in ("ips", "both"):
            vals += e.get("ips", [])
        if kind in ("urls", "both"):
            vals += e.get("urls", [])
    return list(dict.fromkeys(vals))


@pytest.fixture(autouse=True)
def _reset_fake(feed_server):
    fake_feed.STATE["status"] = None
    fake_feed.STATE["hits"].clear()
    yield


# --- fetch_indicator -------------------------------------------------------

@pytest.mark.parametrize("ptype,kind", [("Both", "both"), ("IPs", "ips"), ("URLs", "urls")])
def test_fetch_indicator_types(cfg, ptype, kind):
    out = operations.fetch_indicator(cfg, {"indicator_type": ptype, "limit": 0})
    values = [i["value"] for i in out["indicators"]]
    assert values == expected_all_values(kind)
    assert out["count"] == len(values)
    assert out["up_to_date"] is False
    wanted = {"ips": {"IP"}, "urls": {"URL"}, "both": {"IP", "URL"}}[kind]
    assert {i["type"] for i in out["indicators"]} <= wanted
    assert wanted == {i["type"] for i in out["indicators"]} or kind == "both"


def test_fetch_indicator_limit_and_dedupe(cfg):
    out = operations.fetch_indicator(cfg, {"indicator_type": "Both", "limit": 5})
    assert out["count"] == 5 and len(out["indicators"]) == 5
    values = [i["value"] for i in out["indicators"]]
    assert len(values) == len(set(values))


def test_fetch_indicator_up_to_date(cfg):
    out = operations.fetch_indicator(cfg, {"indicator_type": "Both", "last_pull_time": 4102444800})
    assert out["up_to_date"] is True
    assert out["result"] == "Indicators are up to date"


def test_fetch_indicator_stale_pull_refreshes(cfg):
    out = operations.fetch_indicator(cfg, {"indicator_type": "Both", "last_pull_time": 1})
    assert out["up_to_date"] is False and out["count"] > 0


def test_fetch_indicator_400_fallback_region_only(cfg):
    # Service areas the recorded feed rejects with 400 fall back to the region-only URL (1.0.0 NameError).
    cfg2 = dict(cfg, services="NoSuchArea")
    out = operations.fetch_indicator(cfg2, {"indicator_type": "Both"})
    assert out["count"] > 0
    assert any("ServiceAreas=NoSuchArea" in h for h in fake_feed.STATE["hits"])
    assert any(h.startswith("/endpoints/Worldwide?ClientRequestId=") for h in fake_feed.STATE["hits"])


def test_fetch_indicator_skype_service_area(cfg):
    out = operations.fetch_indicator(dict(cfg, services="Skype"), {"indicator_type": "IPs"})
    assert out["count"] > 0 and all(i["type"] == "IP" for i in out["indicators"])


def test_fetch_indicator_bad_region(cfg):
    with pytest.raises(ConnectorError):
        operations.fetch_indicator(dict(cfg, regions="Mars"), {"indicator_type": "Both"})


def test_fetch_indicator_bad_type(cfg):
    with pytest.raises(ConnectorError):
        operations.fetch_indicator(cfg, {"indicator_type": "Domains"})


def test_fetch_indicator_429_is_connector_error(cfg):
    fake_feed.STATE["status"] = 429
    with pytest.raises(ConnectorError) as e:
        operations.fetch_indicator(cfg, {"indicator_type": "Both"})
    assert "429" in str(e.value)


def test_fetch_indicator_403_is_connector_error(cfg):
    fake_feed.STATE["status"] = 403
    with pytest.raises(ConnectorError):
        operations.fetch_indicator(cfg, {"indicator_type": "Both"})


def test_fetch_indicator_401_is_connector_error(cfg):
    fake_feed.STATE["status"] = 401
    with pytest.raises(ConnectorError):
        operations.fetch_indicator(cfg, {"indicator_type": "Both"})


def test_fetch_indicator_connection_error(cfg, monkeypatch):
    def boom(*a, **k):
        raise requests.exceptions.ConnectionError("no route")
    monkeypatch.setattr(operations.requests, "get", boom)
    with pytest.raises(ConnectorError, match="connection error"):
        operations.fetch_indicator(cfg, {"indicator_type": "Both"})


def test_fetch_indicator_timeout(cfg, monkeypatch):
    def boom(*a, **k):
        raise requests.exceptions.Timeout()
    monkeypatch.setattr(operations.requests, "get", boom)
    with pytest.raises(ConnectorError, match="timed out"):
        operations.fetch_indicator(cfg, {"indicator_type": "Both"})


def test_verify_ssl_defaults_true():
    assert operations._verify({}) is True
    assert operations._verify({"verify_ssl": False}) is False


# --- execute_api_request ---------------------------------------------------

def test_execute_version_200():
    out = operations.execute_api_request({"verify_ssl": False}, {"endpoint": "/version/Worldwide"})
    assert out["status_code"] == 200 and out["body"]["instance"] == "Worldwide"


def test_execute_404_is_returned_not_raised():
    out = operations.execute_api_request({"verify_ssl": False}, {"endpoint": "/endpoints/Nowhere/x/y"})
    assert out["status_code"] == 404


def test_execute_400_invalid_service_area_returned():
    out = operations.execute_api_request({"verify_ssl": False},
                                         {"endpoint": "/endpoints/Worldwide", "query": {"ServiceAreas": "NoSuchArea"}})
    assert out["status_code"] == 400 and "NoSuchArea" in out["body"]


@pytest.mark.parametrize("endpoint", ["/admin/anything", "/version/../admin", "version/Worldwide", ""])
def test_execute_path_guard(endpoint):
    with pytest.raises(ConnectorError):
        operations.execute_api_request({"verify_ssl": False}, {"endpoint": endpoint})


def test_execute_query_must_be_object():
    with pytest.raises(ConnectorError):
        operations.execute_api_request({"verify_ssl": False}, {"endpoint": "/version/Worldwide", "query": "x=1"})


def test_execute_adds_client_request_id():
    operations.execute_api_request({"verify_ssl": False}, {"endpoint": "/version/Worldwide"})
    assert any("ClientRequestId=" in h for h in fake_feed.STATE["hits"][-1:])


def test_health(cfg):
    assert operations.check_health_ex(cfg) is True


# --- incremental pulls (2.0.2) --------------------------------------------

@pytest.mark.parametrize("stamp", [
    "2099-01-01T00:00:00Z",
    "2099-01-01T00:00:00+00:00",
    "2099-01-01T00:00:00.123456+00:00",
])
def test_iso_pull_time_forms_are_accepted(cfg, stamp):
    # arrow's isoformat() (the value the ingestion writes back) carries an offset and microseconds.
    out = operations.fetch_indicator(cfg, {"indicator_type": "Both", "last_pull_time": stamp})
    assert out["up_to_date"] is True


def test_iso_pull_time_in_the_past_refreshes(cfg):
    out = operations.fetch_indicator(cfg, {"indicator_type": "Both",
                                           "last_pull_time": "2000-01-01T00:00:00.000001+00:00"})
    assert out["up_to_date"] is False and out["count"] > 0


def test_naive_iso_pull_time_is_utc(cfg):
    out = operations.fetch_indicator(cfg, {"indicator_type": "Both", "last_pull_time": "2099-01-01T00:00:00"})
    assert out["up_to_date"] is True


def test_bad_pull_time_is_connector_error(cfg):
    with pytest.raises(ConnectorError):
        operations.fetch_indicator(cfg, {"indicator_type": "Both", "last_pull_time": "last tuesday"})


def test_feed_version_is_compared_in_utc():
    import calendar
    assert operations._version_ts("2026103000") == calendar.timegm((2026, 10, 30, 0, 0, 0))
    assert operations._pull_ts("2026-10-30T00:00:00+00:00") == calendar.timegm((2026, 10, 30, 0, 0, 0))


def test_feed_version_update_counter_above_23_parses():
    # nn is the update counter for the day; it was read as an hour, so 24 and up raised.
    import calendar
    assert operations._version_ts("2026103024") == calendar.timegm((2026, 10, 30, 0, 0, 0))


# --- contract --------------------------------------------------------------

def test_every_live_mock_matches_its_model():
    for path in sorted((REPO / "mocks/live").glob("*.json")):
        doc = json.loads(path.read_text())
        assert doc["provenance"] == "live", path.name
        if "result" not in doc:
            assert "error" in doc, path.name
            continue
        op = doc["operation"]
        _, out_model = OPERATION_MODELS[op]
        if op == "fetch_indicator":
            model = FetchIndicatorUpToDate if doc["result"].get("up_to_date") else FetchIndicatorOut
            model.model_validate(doc["result"])
        else:
            ExecuteApiRequestOut.model_validate(doc["result"])


def test_synthetic_mocks_are_marked():
    for path in sorted((REPO / "mocks/synthetic").glob("*.json")):
        doc = json.loads(path.read_text())
        assert doc["provenance"] == "synthetic" and doc.get("basis"), path.name


def test_operation_coverage():
    """Fails if an operation lacks a model, a live mock, or a test that names it."""
    src = (REPO / "tests/test_offline.py").read_text()
    for op in operations.operations:
        assert op in OPERATION_MODELS, f"no model for {op}"
        assert any(json.loads(p.read_text()).get("operation") == op
                   for p in (REPO / "mocks/live").glob("*.json")), f"no live mock for {op}"
        assert op in src or op.replace("_", "") in src.replace("_", ""), f"no test names {op}"
    for status in (401, 403, 429):
        assert (REPO / f"mocks/synthetic/execute_api_request_error_{status}.json").exists()
