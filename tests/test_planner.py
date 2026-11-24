import json
from datetime import date
from pathlib import Path

import pytest

from pawgress.planner import (
    PlanValidationError,
    _distribute_milestone_dates_evenly,
    generate_plan,
    validate_plan,
)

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
        plan = load_fixture("on_track_plan.json")["plan"]
        for phase in plan["milestones"]:
            phase["start_date"] = "2026-11-01"
            phase["rationale"] = "Allow time for research and review."
        return {"message": {"content": json.dumps(plan)}}


def test_generate_plan_uses_model_output_and_validates_it():
    plan = generate_plan(
        "Complete a class documentary", "2026-11-30", client=FakeOllama(), start_date="2026-11-01"
    )
    assert plan["milestones"][1]["title"] == "Submit final video"


@pytest.mark.parametrize("bad_date", ["20261101", "2026-W45-1", "2026-02-30", None])
def test_noncanonical_dates_rejected(bad_date):
    plan = {
        "milestones": [
            {
                "title": "Deliver",
                "due_date": bad_date,
                "tasks": [{"title": "Build", "due_date": "2026-11-01"}],
            }
        ]
    }
    with pytest.raises(PlanValidationError):
        validate_plan(plan, "2026-11-30")


def test_plan_before_start_is_rejected_at_preview():
    fixture = load_fixture("on_track_plan.json")
    with pytest.raises(PlanValidationError, match="before the start"):
        validate_plan(fixture["plan"], fixture["deadline"], start_date="2026-11-30")


def test_metrics_do_not_confuse_json_shape_with_valid_plan():
    from evaluation.run import plan_metrics

    assert not plan_metrics({"milestones": []})["valid_dates_and_hierarchy"]
    assert not plan_metrics(None)["json_object"]


def test_preliminary_rule_cases_match_labeled_contract():
    from evaluation.run import rule_evaluation

    result = rule_evaluation()
    assert result["n"] == 12
    assert result["rule_accuracy"] == 1
    assert result["baseline_accuracy"] < result["rule_accuracy"]


def test_estimates_survive_model_validation_and_database_save(tmp_path):
    from pawgress.db import PawgressDB

    due = "2030-01-22"
    raw = {
        "milestones": [
            {
                "title": "Ship",
                "due_date": due,
                "tasks": [
                    {"title": "Build", "due_date": due, "estimated_minutes": 45, "status": "done"}
                ],
            }
        ]
    }
    plan = validate_plan(raw, due)
    assert plan["milestones"][0]["tasks"][0]["status"] == "not_started"
    with PawgressDB(tmp_path / "estimates.sqlite3") as db:
        pid = db.create_project_with_plan("Ship", due, plan["milestones"])
        assert db.list_tasks(pid)[0]["estimated_minutes"] == 45


def test_invalid_window_rejected_before_model_request():
    class NeverCalled:
        def chat(self, **kwargs):
            pytest.fail("Invalid input must not call a model.")

    with pytest.raises(PlanValidationError, match="before the start date"):
        generate_plan("Ship", "2030-01-01", client=NeverCalled(), start_date="2030-01-02")


class LongTaskPlan:
    def chat(self, **kwargs):
        plan = {
            "milestones": [
                {
                    "title": "Plan the layout",
                    "why": "Define the page structure.",
                    "tasks": [{"title": "Define page requirements", "day": 2, "duration_days": 1}],
                },
                {
                    "title": "Build the site",
                    "why": "Create the agreed pages.",
                    "tasks": [
                        {
                            "title": "Build responsive web pages",
                            "day": 7,
                            "duration_days": 4,
                            "estimated_minutes": 240,
                        }
                    ],
                },
                {
                    "title": "Review the site",
                    "why": "Check the finished pages.",
                    "tasks": [
                        {
                            "title": "Review responsive pages",
                            "day": 10,
                            "duration_days": 1,
                            "depends_on": ["Build responsive web pages"],
                        }
                    ],
                },
            ]
        }
        return {"message": {"content": json.dumps(plan)}}


def test_generation_merges_milestones_to_fit_long_task_without_changing_estimates():
    plan = generate_plan(
        "Build and review a small responsive website",
        "2030-01-10",
        client=LongTaskPlan(),
        start_date="2030-01-01",
        milestone_detail="low",
    )
    milestones = plan["milestones"]
    tasks = [task for milestone in milestones for task in milestone["tasks"]]
    by_title = {task["title"]: task for task in tasks}

    assert len(milestones) == 2
    assert [task["title"] for task in tasks] == [
        "Define page requirements",
        "Build responsive web pages",
        "Review responsive pages",
    ]
    assert by_title["Build responsive web pages"]["duration_days"] == 4
    assert by_title["Build responsive web pages"]["estimated_minutes"] == 240
    assert by_title["Build responsive web pages"]["due_date"] == "2030-01-09"
    assert by_title["Review responsive pages"]["due_date"] == "2030-01-10"
    assert milestones[0]["start_date"] == "2030-01-01"
    assert milestones[0]["due_date"] == "2030-01-05"
    assert milestones[1]["start_date"] == "2030-01-06"
    assert milestones[1]["due_date"] == "2030-01-10"
    assert plan["planned_completion_date"] == "2030-01-10"


def test_single_task_longer_than_project_window_is_reported_as_infeasible():
    plan = {
        "milestones": [
            {
                "title": "Build",
                "tasks": [
                    {
                        "title": "Build responsive web pages",
                        "due_date": "2030-01-03",
                        "duration_days": 4,
                    }
                ],
            }
        ]
    }
    with pytest.raises(PlanValidationError, match="entire project window has only 3"):
        _distribute_milestone_dates_evenly(plan, date(2030, 1, 1), date(2030, 1, 3))
