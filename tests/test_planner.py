import json
from pathlib import Path

import pytest

from planner import PlanValidationError, generate_plan, validate_plan


FIXTURES = Path(__file__).parents[1] / "data" / "fixtures"


def load_fixture(name):
    return json.loads((FIXTURES / name).read_text())


def test_valid_fixture_is_cleaned_and_has_default_task_status():
    fixture = load_fixture("on_track_plan.json")
    plan = validate_plan(fixture["plan"], fixture["deadline"])
    assert plan["milestones"][0]["tasks"][0]["status"] == "not_started"


def test_task_after_milestone_is_rejected():
    fixture = load_fixture("invalid_dates_plan.json")
    with pytest.raises(PlanValidationError, match="after its milestone"):
        validate_plan(fixture["plan"], fixture["deadline"])


class FakeOllama:
    def chat(self, **kwargs):
        assert kwargs["format"]["required"] == ["milestones"]
        return {"message": {"content": json.dumps(load_fixture("on_track_plan.json")["plan"])}}


def test_generate_plan_uses_model_output_and_validates_it():
    plan = generate_plan("Complete a class documentary", "2026-11-30", client=FakeOllama())
    assert plan["milestones"][1]["title"] == "Submit final video"
