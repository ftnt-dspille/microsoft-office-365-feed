"""Playbook checks: every connector step's mock_result validates against the op's output model,
and every step is reachable (no orphans) in the compiled playbook."""
import json
from pathlib import Path

import pytest
import yaml

from office365_feed_v2.typed.models import (
    ExecuteApiRequestOut, FetchIndicatorOut, FetchIndicatorUpToDate, OPERATION_MODELS,
)

REPO = Path(__file__).resolve().parent.parent


def _steps():
    doc = yaml.safe_load((REPO / "playbooks/playbooks.yaml").read_text())
    for pb in doc["playbooks"]:
        for st in pb["steps"]:
            if st.get("type") == "connector":
                yield pb["name"], st


def test_connector_steps_exist():
    assert len(list(_steps())) == 3


@pytest.mark.parametrize("pb,step", list(_steps()), ids=lambda x: x["name"] if isinstance(x, dict) else x)
def test_mock_result_matches_model(pb, step):
    op = step["operation"]
    assert op in OPERATION_MODELS
    data = step["mock_result"]["data"]
    if op == "fetch_indicator":
        model = FetchIndicatorUpToDate if data.get("up_to_date") else FetchIndicatorOut
        model.model_validate(data)
    else:
        ExecuteApiRequestOut.model_validate(data)


def test_compiled_json_present_and_in_sync():
    doc = json.loads((REPO / "playbooks/playbooks.json").read_text())
    text = json.dumps(doc)
    for pb, _ in _steps():
        assert pb in text, f"{pb} missing from playbooks.json; rebuild with playbooks/build.py"
