"""Model-selected phase counts/ranges survive generation, review and persistence."""

import json
import sqlite3
from copy import deepcopy
from datetime import date, timedelta

import pytest

from pawgress.planner import PlanValidationError, generate_plan, validate_plan
from pawgress.ui_backend import Workspace
from tests.helpers import button, run_app


def allocated_plan(lengths, start, deadline=None):
    phases = []
    current = start
    for index, days in enumerate(lengths):
        end = current + timedelta(days=days - 1)
        phases.append(
            {
                "title": f"Deliverable {index + 1}",
                "start_date": current.isoformat(),
                "due_date": end.isoformat(),
                "rationale": f"This deliverable needs {days} days for its specific work and review.",
                "tasks": [
                    {"title": f"Produce deliverable {index + 1}", "due_date": end.isoformat()}
                ],
            }
        )
        current = end + timedelta(days=1)
    if deadline is not None:
        phases[-1]["due_date"] = date.fromisoformat(str(deadline)).isoformat()
    return {"milestones": phases}


class ModelOutputs:
    def __init__(self, *plans):
        self.plans = list(plans)
        self.requests = []

    def chat(self, **kwargs):
        self.requests.append(deepcopy(kwargs))
        return {"role": "assistant", "content": json.dumps(self.plans.pop(0))}


def test_long_window_compressed_schedule_is_rejected_and_retried_near_selected_deadline():
    start = date(2026, 11, 27)
    deadline = date(2027, 1, 14)

    def schedule(task_day, milestone_day):
        return {
            "milestones": [
                {
                    "title": "Campaign delivery",
                    "start_day": 1,
                    "end_day": milestone_day,
                    "why": "Complete the campaign work and final report.",
                    "tasks": [
                        {
                            "title": "Prepare final campaign report",
                            "day": task_day,
                            "duration_days": 1,
                            "depends_on": [],
                        }
                    ],
                }
            ]
        }

    model = ModelOutputs(schedule(5, 5), schedule(46, 49))
    plan = generate_plan(
        "Prepare a campaign report",
        deadline.isoformat(),
        start_date=start.isoformat(),
        client=model,
    )

    assert len(model.requests) == 2
    assert (
        "finishes 44 days before the selected target"
        in model.requests[1]["messages"][-1]["content"]
    )
    assert plan["planned_completion_date"] == (start + timedelta(days=45)).isoformat()
    assert plan["milestones"][-1]["due_date"] == deadline.isoformat()


def test_plan_retries_when_final_milestone_does_not_reach_project_deadline():
    start = date(2026, 11, 30)
    deadline = date(2027, 1, 27)

    def schedule(milestone_day):
        return {
            "milestones": [
                {
                    "title": "Final review and handoff",
                    "start_day": 53,
                    "end_day": milestone_day,
                    "why": "Complete review and deliver the final handoff.",
                    "tasks": [
                        {
                            "title": "Complete final review",
                            "day": 53,
                            "duration_days": 1,
                            "depends_on": [],
                            "estimated_minutes": 60,
                            "daily_work": [{"day": 53, "minutes": 60}],
                        }
                    ],
                }
            ]
        }

    model = ModelOutputs(schedule(53), schedule(59))
    plan = generate_plan(
        "Complete final review and handoff",
        deadline.isoformat(),
        start_date=start.isoformat(),
        client=model,
    )

    assert len(model.requests) == 2
    assert "final milestone ends on 2027-01-21" in model.requests[1]["messages"][-1]["content"]
    assert plan["planned_completion_date"] == (start + timedelta(days=52)).isoformat()
    assert plan["milestones"][-1]["due_date"] == deadline.isoformat()


def test_plan_retry_corrects_inclusive_task_span_before_milestone_start():
    start = date(2026, 11, 12)
    deadline = date(2026, 11, 21)
    invalid = {
        "milestones": [
            {
                "title": "Audience research",
                "start_day": 3,
                "end_day": 10,
                "why": "Define the audience before preparing the campaign.",
                "tasks": [
                    {
                        "title": "Define user personas",
                        "day": 4,
                        "duration_days": 3,
                        "depends_on": [],
                        "estimated_minutes": 90,
                    }
                ],
            }
        ]
    }
    corrected = deepcopy(invalid)
    corrected["milestones"][0]["tasks"][0]["duration_days"] = 2
    model = ModelOutputs(invalid, corrected)

    plan = generate_plan(
        "Prepare a campus campaign",
        deadline.isoformat(),
        start_date=start.isoformat(),
        client=model,
    )

    task = plan["milestones"][0]["tasks"][0]
    assert len(model.requests) == 2
    correction = model.requests[1]["messages"][-1]["content"]
    assert "task.day - duration_days + 1" in correction
    assert "on or after its milestone start_day" in correction
    assert task["duration_days"] == 2
    assert task["due_date"] == "2026-11-15"


def test_repeated_milestone_start_conflict_has_relevant_failure_guidance():
    start = date(2026, 11, 12)
    invalid = {
        "milestones": [
            {
                "title": "Audience research",
                "start_day": 3,
                "end_day": 10,
                "why": "Define the audience before preparing the campaign.",
                "tasks": [
                    {
                        "title": "Define user personas",
                        "day": 4,
                        "duration_days": 3,
                        "depends_on": [],
                    }
                ],
            }
        ]
    }
    model = ModelOutputs(invalid, invalid)

    with pytest.raises(PlanValidationError, match="shorten its inclusive duration") as exc:
        generate_plan(
            "Prepare a campus campaign",
            "2026-11-21",
            start_date=start.isoformat(),
            client=model,
        )

    assert "increasing daily capacity or budget" not in str(exc.value)
    assert "Nothing was saved" in str(exc.value)


def test_plan_is_rejected_if_final_milestone_ends_before_deadline():
    start = date(2030, 1, 1)
    raw = {
        "milestones": [
            {
                "title": "Final handoff",
                "start_day": 1,
                "end_day": 9,
                "why": "Review and hand off the final work.",
                "tasks": [
                    {
                        "title": "Deliver final files",
                        "day": 9,
                        "duration_days": 1,
                        "depends_on": [],
                        "estimated_minutes": 60,
                        "daily_work": [{"day": 9, "minutes": 60}],
                    }
                ],
            }
        ]
    }

    with pytest.raises(
        PlanValidationError, match="final milestone ends.*before the selected project deadline"
    ):
        generate_plan(
            "Complete final handoff",
            "2030-01-10",
            start_date=start.isoformat(),
            client=ModelOutputs(raw),
            max_retries=0,
        )


def test_truncated_plan_retries_with_a_larger_output_budget():
    start = date(2030, 1, 1)
    plan = {
        "milestones": [
            {
                "title": "Final delivery",
                "start_day": 1,
                "end_day": 10,
                "why": "Prepare and deliver the requested output.",
                "tasks": [
                    {
                        "title": "Deliver final output",
                        "day": 8,
                        "duration_days": 1,
                        "depends_on": [],
                        "estimated_minutes": 60,
                    }
                ],
            }
        ]
    }

    class TruncatedClient:
        def __init__(self):
            self.requests = []
            self.last_metrics = {}

        def chat(self, **kwargs):
            self.requests.append(deepcopy(kwargs))
            if len(self.requests) == 1:
                self.last_metrics = {"done_reason": "length"}
                return {"content": "{"}
            self.last_metrics = {"done_reason": "stop"}
            return {"content": json.dumps(plan)}

    client = TruncatedClient()
    result = generate_plan(
        "Deliver the final output",
        "2030-01-10",
        start_date=start.isoformat(),
        client=client,
    )

    assert len(client.requests) == 2
    assert client.requests[0]["options"]["num_predict"] == 1536
    assert client.requests[1]["options"]["num_predict"] == 2560
    assert result["milestones"][-1]["due_date"] == "2030-01-10"


def test_repeated_output_truncation_returns_a_specific_actionable_message():
    class AlwaysTruncated:
        last_metrics = {"done_reason": "length"}

        def chat(self, **kwargs):
            return {"content": "{"}

    with pytest.raises(PlanValidationError, match=r"expanded output limit \(2560 tokens\)") as exc:
        generate_plan(
            "Prepare a very detailed project plan",
            "2030-01-10",
            start_date="2030-01-01",
            client=AlwaysTruncated(),
        )
    assert "increasing available time or budget" not in str(exc.value)
    assert "No project data was saved" in str(exc.value)


@pytest.mark.parametrize("lengths", [[3, 2, 1, 4], [5, 3, 2], [1, 9], [10]])
def test_model_choices_are_preserved_without_count_or_duration_template(lengths):
    start = date(2030, 1, 1)
    raw = allocated_plan(lengths, start, "2030-01-10")
    original = deepcopy(raw)
    model = ModelOutputs(raw)
    plan = generate_plan(
        "Ship the project", "2030-01-10", start_date=start.isoformat(), client=model
    )
    assert len(model.requests) == 1
    assert (
        "Available calendar days (both endpoints included): 10"
        in model.requests[0]["messages"][0]["content"]
    )
    prompt = model.requests[0]["messages"][0]["content"].lower()
    assert "treat the selected target date as the intended project completion date" in prompt
    assert "schedule the final required task within the last 10% of the window" in prompt
    assert "the final milestone must end exactly on the project deadline" in prompt
    assert len(plan["milestones"]) == len(lengths)
    for expected, actual in zip(raw["milestones"], plan["milestones"]):
        assert actual["start_date"] == expected["start_date"]
        assert actual["due_date"] == expected["due_date"]
        assert actual["rationale"] == expected["rationale"]
    assert raw == original


@pytest.mark.parametrize("lengths", [[3, 2, 1, 5], [5, 3, 2, 1]])
def test_justified_overlap_is_not_rescaled_to_equal_or_sequential_days(lengths):
    plan = allocated_plan(lengths, date(2030, 1, 1))
    last = plan["milestones"][-1]
    last["start_date"] = (date(2030, 1, 10) - timedelta(days=lengths[-1] - 1)).isoformat()
    last["due_date"] = "2030-01-10"
    last["tasks"][0]["due_date"] = last["due_date"]
    last["rationale"] = "Independent production overlaps the final review day."
    model = ModelOutputs(plan)
    result = generate_plan(
        "Ship overlapping workstreams", "2030-01-10", start_date="2030-01-01", client=model
    )
    assert [(p["start_date"], p["due_date"]) for p in result["milestones"]] == [
        (p["start_date"], p["due_date"]) for p in plan["milestones"]
    ]


def test_inconsistent_dates_are_corrected_by_a_second_model_output_not_python():
    bad = allocated_plan([3, 2, 1, 4], date(2030, 1, 1))
    bad["milestones"][0]["tasks"][0]["due_date"] = "2030-01-04"
    corrected = allocated_plan([6, 4], date(2030, 1, 1), "2030-01-10")
    model = ModelOutputs(bad, corrected)
    result = generate_plan("Ship", "2030-01-10", start_date="2030-01-01", client=model)
    assert len(model.requests) == 2
    correction = model.requests[1]["messages"][-1]["content"]
    assert "after its milestone" in correction
    assert "2030-01-04" in correction and "2030-01-03" in correction
    assert [p["due_date"] for p in result["milestones"]] == ["2030-01-06", "2030-01-10"]
    assert len(result["milestones"]) == 2


def test_repeated_invalid_output_stops_without_inventing_a_schedule():
    bad = allocated_plan([11], date(2030, 1, 1))
    model = ModelOutputs(bad, bad)
    with pytest.raises(PlanValidationError, match="after 2 attempt"):
        generate_plan("Ship", "2030-01-10", start_date="2030-01-01", client=model)
    assert len(model.requests) == 2


@pytest.mark.parametrize(
    "change", ["missing_start", "missing_reason", "task_before_phase", "reversed_range"]
)
def test_timing_contract_checks_consistency_without_allocating_days(change):
    raw = allocated_plan([5, 5], date(2030, 1, 1))
    phase = raw["milestones"][1]
    if change == "missing_start":
        phase.pop("start_date")
    elif change == "missing_reason":
        phase.pop("rationale")
    elif change == "task_before_phase":
        phase["tasks"][0]["due_date"] = "2030-01-05"
    else:
        phase["start_date"] = "2030-01-11"
    with pytest.raises(PlanValidationError):
        validate_plan(raw, "2030-01-10", start_date="2030-01-01", require_schedule=True)


def test_existing_database_is_upgraded_without_fabricating_legacy_ranges(tmp_path):
    path = tmp_path / "legacy.sqlite3"
    workspace = Workspace(path)
    due = (date.today() + timedelta(days=15)).isoformat()
    legacy_plan = {
        "milestones": [
            {
                "title": "Legacy stage",
                "due_date": due,
                "tasks": [{"title": "Work", "due_date": due}],
            }
        ]
    }
    pid = workspace.save_plan("Legacy", due, legacy_plan, draft_token="legacy-existing")
    before = workspace.snapshot(pid)
    with sqlite3.connect(path) as connection:
        connection.execute("ALTER TABLE projects DROP COLUMN start_date")
        connection.execute("ALTER TABLE milestones DROP COLUMN start_date")
        connection.execute("ALTER TABLE milestones DROP COLUMN rationale")
    for _ in range(2):
        saved = Workspace(path).snapshot(pid)
        assert saved["project"]["id"] == pid
        assert saved["project"]["start_date"] is None
        assert saved["milestones"][0]["start_date"] is None
        assert saved["milestones"][0]["rationale"] is None
        assert saved["tasks"] == before["tasks"]
        assert (
            Workspace(path).save_plan("Legacy", due, legacy_plan, draft_token="legacy-existing")
            == pid
        )
        assert len(Workspace(path).list_projects()) == 1


def test_ui_reviews_and_saves_the_user_period_and_model_chosen_ranges(tmp_path, monkeypatch):
    from pawgress import app as pawgress_app

    path = tmp_path / "adaptive.sqlite3"
    monkeypatch.setenv("PAWGRESS_DB_PATH", str(path))
    start = date.today() + timedelta(days=5)
    deadline = start + timedelta(days=9)
    raw = allocated_plan([3, 2, 1, 4], start, deadline)
    calls = []

    def model_plan(goal, due, **kwargs):
        calls.append(kwargs)
        assert kwargs["start_date"] == start.isoformat()
        assert due == deadline.isoformat()
        return validate_plan(raw, due, start_date=kwargs["start_date"], require_schedule=True)

    monkeypatch.setattr(pawgress_app, "generate_plan", model_plan)
    app = run_app()
    button(app, "New project").click().run()
    app.text_area(key="goal_text").set_value("Build a project with dependent workstreams.")
    app.date_input(key="goal_start").set_value(start)
    app.date_input(key="goal_deadline").set_value(deadline)
    button(app, "Generate plan").click().run()
    assert not app.exception
    assert len(calls) == 1
    assert any("3 calendar day(s)" in c.value for c in app.caption)
    app.checkbox[0].check()
    button(app, "Save plan").click().run()
    assert not app.exception
    ws = Workspace(path)
    pid = ws.list_projects()[0]["id"]
    saved = ws.snapshot(pid)
    assert saved["project"]["start_date"] == start.isoformat()
    assert len(saved["milestones"]) == 4
    for actual, expected in zip(saved["milestones"], raw["milestones"]):
        for key in ("start_date", "due_date", "rationale"):
            assert actual[key] == expected[key]
    assert not run_app().exception


def test_compact_model_offsets_become_exact_dates_without_changing_allocation():
    wire = {
        "milestones": [
            {
                "title": "Prepare",
                "start_day": 1,
                "end_day": 3,
                "why": "Clarify the deliverable.",
                "tasks": [{"title": "Write brief", "day": 3}],
            },
            {
                "title": "Build",
                "start_day": 4,
                "end_day": 8,
                "why": "Most effort is production.",
                "tasks": [
                    {"title": "Produce draft", "day": 7},
                    {"title": "Review draft", "day": 8},
                ],
            },
            {
                "title": "Ship",
                "start_day": 9,
                "end_day": 10,
                "why": "Check and submit.",
                "tasks": [{"title": "Submit", "day": 10}],
            },
        ]
    }
    model = ModelOutputs(wire)
    plan = generate_plan("Ship", "2030-01-10", start_date="2030-01-01", client=model)
    assert [(p["start_date"], p["due_date"]) for p in plan["milestones"]] == [
        ("2030-01-01", "2030-01-03"),
        ("2030-01-04", "2030-01-08"),
        ("2030-01-09", "2030-01-10"),
    ]
    assert len(plan["milestones"][1]["tasks"]) == 2
    schema = model.requests[0]["format"]["properties"]["milestones"]["items"]["properties"]
    assert schema["start_day"]["maximum"] == 10
    assert schema["tasks"]["items"]["properties"]["day"]["maximum"] == 10


def test_long_date_window_keeps_the_final_target_date_available_across_year_boundary():
    start = date(2026, 11, 30)
    deadline = date(2027, 1, 27)
    wire = {
        "milestones": [
            {
                "title": "Final handoff",
                "start_day": 1,
                "end_day": 59,
                "why": "Complete the final review and handoff near the target date.",
                "tasks": [
                    {
                        "title": "Complete final review",
                        "day": 58,
                        "duration_days": 1,
                        "depends_on": [],
                        "estimated_minutes": 60,
                        "daily_work": [{"day": 58, "minutes": 60}],
                    },
                    {
                        "title": "Deliver final files",
                        "day": 59,
                        "duration_days": 1,
                        "depends_on": ["Complete final review"],
                        "estimated_minutes": 60,
                        "daily_work": [{"day": 59, "minutes": 60}],
                    },
                ],
            }
        ]
    }
    model = ModelOutputs(wire)

    plan = generate_plan(
        "Complete a campaign handoff",
        deadline.isoformat(),
        start_date=start.isoformat(),
        client=model,
    )

    prompt = model.requests[0]["messages"][0]["content"]
    assert "Project deadline: 2027-01-27" in prompt
    assert "available_days=59" in prompt
    assert plan["planned_completion_date"] == deadline.isoformat()
    assert plan["milestones"][0]["due_date"] == deadline.isoformat()


def test_daily_work_output_is_requested_only_when_time_constraints_need_it():
    from pawgress.planner import _model_schema

    default_schema = _model_schema(10)
    default_task = default_schema["properties"]["milestones"]["items"]["properties"]["tasks"][
        "items"
    ]
    assert "daily_work" not in default_task["properties"]
    assert "daily_work" not in default_task["required"]

    capacity_schema = _model_schema(10, constraints={"daily_capacity_minutes": 120})
    capacity_task = capacity_schema["properties"]["milestones"]["items"]["properties"]["tasks"][
        "items"
    ]
    assert "daily_work" in capacity_task["properties"]
    assert "daily_work" in capacity_task["required"]
    assert capacity_task["properties"]["daily_work"]["items"]["properties"]["day"]["maximum"] == 10

    budget_schema = _model_schema(10, constraints={"budget_amount": 100})
    budget_task = budget_schema["properties"]["milestones"]["items"]["properties"]["tasks"]["items"]
    assert "estimated_cost" in budget_task["required"]
    assert "daily_work" not in budget_task["properties"]


@pytest.mark.parametrize("day", [0, 11, True, 2.5])
def test_compact_invalid_days_are_rejected_not_clamped(day):
    raw = {
        "milestones": [
            {
                "title": "Ship",
                "start_day": 1,
                "end_day": day,
                "why": "Prepare and submit.",
                "tasks": [{"title": "Submit", "day": day}],
            }
        ]
    }
    with pytest.raises(PlanValidationError, match="integer in 1..10"):
        generate_plan(
            "Ship", "2030-01-10", start_date="2030-01-01", client=ModelOutputs(raw), max_retries=0
        )


@pytest.mark.parametrize(
    "level,count,lower,upper,tokens",
    [
        ("auto", 2, 1, None, 1536),
        ("low", 3, 3, 5, 1536),
        ("low", 5, 3, 5, 1536),
        ("medium", 5, 5, 9, 3072),
        ("medium", 9, 5, 9, 3072),
        ("high", 10, 10, None, 6144),
        ("high", 14, 10, None, 6144),
        ("maximum", 14, 1, None, 8192),
    ],
)
def test_selected_detail_controls_count_bounds_and_output_room(level, count, lower, upper, tokens):
    from pawgress.planner import PLAN_SCHEMA

    raw = allocated_plan([1] * count, date(2030, 1, 1), "2030-01-20")
    model = ModelOutputs(raw)
    result = generate_plan(
        "Deliver a detailed project",
        "2030-01-20",
        start_date="2030-01-01",
        milestone_detail=level,
        client=model,
    )
    assert len(result["milestones"]) == count
    schema = model.requests[0]["format"]["properties"]["milestones"]
    assert schema["minItems"] == lower
    assert schema.get("maxItems") == upper
    assert model.requests[0]["options"]["num_predict"] == tokens
    assert PLAN_SCHEMA["properties"]["milestones"]["minItems"] == 1
    assert "maxItems" not in PLAN_SCHEMA["properties"]["milestones"]
    assert [p["due_date"] for p in result["milestones"]] == [
        p["due_date"] for p in raw["milestones"]
    ]


def test_detail_count_mismatch_is_corrected_by_the_ai_not_padded_by_python():
    model = ModelOutputs(
        allocated_plan([1, 1], date(2030, 1, 1)),
        allocated_plan([1, 2, 1, 3], date(2030, 1, 1), "2030-01-20"),
    )
    result = generate_plan(
        "Ship", "2030-01-20", start_date="2030-01-01", milestone_detail="low", client=model
    )
    assert len(model.requests) == 2
    assert "model returned 2" in model.requests[1]["messages"][0]["content"]
    assert len(result["milestones"]) == 4
    assert result["milestones"][-1]["due_date"] == "2030-01-20"


def test_unknown_detail_rejected_before_model_call():
    model = ModelOutputs()
    with pytest.raises(PlanValidationError, match="valid milestone detail"):
        generate_plan(
            "Ship", "2030-01-20", start_date="2030-01-01", milestone_detail="unknown", client=model
        )
    assert model.requests == []


def test_detail_selection_reaches_model_and_survives_approval_and_restart(tmp_path, monkeypatch):
    from pawgress import app as pawgress_app

    path = tmp_path / "detail.sqlite3"
    monkeypatch.setenv("PAWGRESS_DB_PATH", str(path))
    start = date.today() + timedelta(days=2)
    raw = allocated_plan([1, 2, 1, 1, 2, 1], start, start + timedelta(days=12))

    def model_plan(goal, due, **kwargs):
        assert kwargs["milestone_detail"] == "medium"
        return validate_plan(raw, due, start_date=kwargs["start_date"], require_schedule=True)

    monkeypatch.setattr(pawgress_app, "generate_plan", model_plan)
    app = run_app()
    button(app, "New project").click().run()
    app.text_area(key="goal_text").set_value("Prepare a campaign with distinct deliverables.")
    app.selectbox(key="goal_milestone_detail").select("medium")
    app.date_input(key="goal_start").set_value(start)
    selected_start = app.date_input(key="goal_start").value
    if isinstance(selected_start, tuple):
        assert len(selected_start) == 1
        selected_start = selected_start[0]
    assert selected_start == start
    app.date_input(key="goal_deadline").set_value(start + timedelta(days=12))
    selected_deadline = app.date_input(key="goal_deadline").value
    if isinstance(selected_deadline, tuple):
        assert len(selected_deadline) == 1
        selected_deadline = selected_deadline[0]
    assert selected_deadline == start + timedelta(days=12)
    button(app, "Generate plan").click().run()
    assert not app.exception
    assert app.session_state.draft["milestone_detail"] == "medium"
    assert any("Medium" in c.value and "6 generated" in c.value for c in app.caption)
    app.checkbox[0].check()
    button(app, "Save plan").click().run()
    assert not app.exception
    ws = Workspace(path)
    pid = ws.list_projects()[0]["id"]
    assert Workspace(path).snapshot(pid)["project"]["milestone_detail"] == "medium"
    assert len(ws.snapshot(pid)["milestones"]) == 6
