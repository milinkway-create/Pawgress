"""AI-selected milestone counts receive even date ranges and validated task dates."""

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


def test_long_window_allows_early_task_finish_when_final_milestone_covers_deadline():
    start = date(2026, 11, 1)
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

    # Last real work finishes 53 days before the deadline; the final milestone
    # still covers the selected target date.
    model = ModelOutputs(schedule(22, 75))
    plan = generate_plan(
        "Prepare a campaign report",
        deadline.isoformat(),
        start_date=start.isoformat(),
        client=model,
    )

    assert len(model.requests) == 1
    assert plan["planned_completion_date"] == "2026-11-22"
    assert plan["milestones"][-1]["due_date"] == deadline.isoformat()


def test_short_model_milestone_window_is_evenly_extended_to_deadline():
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

    model = ModelOutputs(schedule(53))
    plan = generate_plan(
        "Complete final review and handoff",
        deadline.isoformat(),
        start_date=start.isoformat(),
        client=model,
    )

    assert len(model.requests) == 1
    assert plan["planned_completion_date"] == (start + timedelta(days=52)).isoformat()
    assert plan["milestones"][-1]["due_date"] == deadline.isoformat()
    assert plan["milestones"][-1]["start_date"] == start.isoformat()


def test_task_span_is_shifted_into_even_milestone_without_changing_duration():
    start = date(2026, 11, 12)
    deadline = date(2026, 11, 21)
    invalid = {
        "milestones": [
            {
                "title": "Setup",
                "start_day": 1,
                "end_day": 5,
                "why": "Prepare the project.",
                "tasks": [{"title": "Confirm scope", "day": 3}],
            },
            {
                "title": "Audience research",
                "start_day": 6,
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
            },
        ]
    }
    model = ModelOutputs(invalid)

    plan = generate_plan(
        "Prepare a campus campaign",
        deadline.isoformat(),
        start_date=start.isoformat(),
        client=model,
    )

    task = plan["milestones"][1]["tasks"][0]
    assert len(model.requests) == 1
    assert task["duration_days"] == 3
    assert task["due_date"] == "2026-11-19"
    assert plan["milestones"][1]["start_date"] == "2026-11-17"
    assert plan["milestones"][1]["due_date"] == "2026-11-21"
    assert any(c["kind"] == "task_date" for c in plan["automatic_corrections"])


def test_even_milestone_partition_stays_inside_project_start_and_deadline():
    start = date(2026, 11, 14)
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
                        "day": 3,
                        "duration_days": 4,
                        "depends_on": [],
                    }
                ],
            }
        ]
    }
    model = ModelOutputs(invalid)

    plan = generate_plan(
        "Prepare a campus campaign",
        "2026-11-24",
        start_date=start.isoformat(),
        client=model,
        max_retries=0,
    )
    assert plan["milestones"][0]["start_date"] == start.isoformat()
    assert plan["milestones"][-1]["due_date"] == "2026-11-24"


def test_final_milestone_is_assigned_through_deadline_even_if_model_ends_early():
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

    plan = generate_plan(
        "Complete final handoff",
        "2030-01-10",
        start_date=start.isoformat(),
        client=ModelOutputs(raw),
        max_retries=0,
    )
    assert plan["milestones"][-1]["due_date"] == "2030-01-10"
    assert plan["planned_completion_date"] == "2030-01-09"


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
def test_milestones_are_split_evenly_across_inclusive_project_window(lengths):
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
    assert "selected target as the hard project deadline" in prompt
    assert "actual tasks may finish earlier" in prompt
    assert "schedule the final required task within the last 10%" not in prompt
    assert "divides the inclusive project date range evenly" in prompt
    assert len(plan["milestones"]) == len(lengths)
    assert plan["milestones"][0]["start_date"] == "2030-01-01"
    assert plan["milestones"][-1]["due_date"] == "2030-01-10"
    lengths_in_days = [
        (date.fromisoformat(m["due_date"]) - date.fromisoformat(m["start_date"])).days + 1
        for m in plan["milestones"]
    ]
    assert max(lengths_in_days) - min(lengths_in_days) <= 1
    for milestone in plan["milestones"]:
        for task in milestone["tasks"]:
            task_end = date.fromisoformat(task["due_date"])
            task_start = task_end - timedelta(days=task["duration_days"] - 1)
            assert task_start >= date.fromisoformat(milestone["start_date"])
            assert task_end <= date.fromisoformat(milestone["due_date"])
    assert raw == original


def test_independent_overlapping_tasks_are_kept_inside_even_milestone_window():
    plan = {
        "milestones": [
            {
                "title": "Production",
                "start_date": "2030-01-01",
                "due_date": "2030-01-10",
                "rationale": "Independent workstreams can overlap.",
                "tasks": [
                    {"title": "Draft copy", "due_date": "2030-01-06", "duration_days": 4},
                    {"title": "Create visuals", "due_date": "2030-01-07", "duration_days": 4},
                ],
            }
        ]
    }
    model = ModelOutputs(plan)
    result = generate_plan(
        "Ship overlapping workstreams", "2030-01-10", start_date="2030-01-01", client=model
    )
    tasks = result["milestones"][0]["tasks"]
    assert tasks[0]["due_date"] == "2030-01-06"
    assert tasks[1]["due_date"] == "2030-01-07"


def test_task_outside_even_milestone_is_corrected_without_an_extra_model_call():
    bad = allocated_plan([3, 2, 1, 4], date(2030, 1, 1))
    bad["milestones"][0]["tasks"][0]["due_date"] = "2030-01-04"
    model = ModelOutputs(bad)
    result = generate_plan("Ship", "2030-01-10", start_date="2030-01-01", client=model)
    assert len(model.requests) == 1
    assert result["milestones"][0]["tasks"][0]["due_date"] == "2030-01-03"
    assert [p["due_date"] for p in result["milestones"]] == [
        "2030-01-03",
        "2030-01-06",
        "2030-01-08",
        "2030-01-10",
    ]


def test_generated_dependency_dates_are_resequenced_and_revalidated():
    raw = {
        "milestones": [
            {
                "title": "Research and analysis",
                "start_day": 1,
                "end_day": 10,
                "why": "Research before analyzing audience behavior.",
                "tasks": [
                    {
                        "title": "Research competitor campaigns",
                        "day": 9,
                        "duration_days": 1,
                        "depends_on": [],
                    },
                    {
                        "title": "Analyze audience behavior trends",
                        "day": 6,
                        "duration_days": 2,
                        "depends_on": ["Research competitor campaigns"],
                    },
                ],
            }
        ]
    }
    model = ModelOutputs(raw)
    plan = generate_plan(
        "Research and analyze audience behavior",
        "2030-01-10",
        start_date="2030-01-01",
        client=model,
    )
    tasks = {task["title"]: task for task in plan["milestones"][0]["tasks"]}
    prerequisite = tasks["Research competitor campaigns"]
    dependent = tasks["Analyze audience behavior trends"]

    assert len(model.requests) == 1
    assert prerequisite["due_date"] == "2030-01-08"
    assert dependent["due_date"] == "2030-01-10"
    assert dependent["due_date"] > prerequisite["due_date"]
    assert any(
        item.get("reason") == "dependency"
        for item in plan["automatic_corrections"]
        if item["kind"] == "task_date"
    )


def test_dependency_chain_that_cannot_fit_even_milestone_is_rejected():
    raw = {
        "milestones": [
            {
                "title": "Sequential delivery",
                "start_day": 1,
                "end_day": 10,
                "why": "Complete both required sequential tasks.",
                "tasks": [
                    {
                        "title": "Build the full draft",
                        "day": 6,
                        "duration_days": 6,
                        "depends_on": [],
                    },
                    {
                        "title": "Review and submit the full draft",
                        "day": 10,
                        "duration_days": 5,
                        "depends_on": ["Build the full draft"],
                    },
                ],
            }
        ]
    }
    with pytest.raises(PlanValidationError, match="Dependency chain.*cannot fit"):
        generate_plan(
            "Build then review a full draft",
            "2030-01-10",
            start_date="2030-01-01",
            client=ModelOutputs(raw),
            max_retries=0,
        )


def test_repeated_invalid_output_stops_without_inventing_a_schedule():
    bad = allocated_plan([11], date(2030, 1, 1))
    bad["milestones"][0]["tasks"][0]["duration_days"] = 11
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


def test_ui_reviews_and_saves_the_user_period_and_generated_ranges(tmp_path, monkeypatch):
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


def test_compact_model_offsets_become_even_milestone_windows():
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
        ("2030-01-01", "2030-01-04"),
        ("2030-01-05", "2030-01-07"),
        ("2030-01-08", "2030-01-10"),
    ]
    assert len(plan["milestones"][1]["tasks"]) == 2
    schema = model.requests[0]["format"]["properties"]["milestones"]["items"]["properties"]
    assert "start_day" not in schema
    assert "end_day" not in schema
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
    spans = [
        (date.fromisoformat(p["due_date"]) - date.fromisoformat(p["start_date"])).days + 1
        for p in result["milestones"]
    ]
    assert max(spans) - min(spans) <= 1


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


def test_replan_stretches_milestones_to_extended_deadline_and_streams_progress():
    from pawgress.planner import propose_replan

    today = date.today()
    old_deadline = today + timedelta(days=10)
    new_deadline = today + timedelta(days=30)
    snapshot = {
        "project": {
            "id": 7,
            "display_name": "Campaign",
            "goal": "Launch the campaign",
            "start_date": today.isoformat(),
            "deadline": old_deadline.isoformat(),
        },
        "milestones": [
            {
                "id": 10,
                "title": "Research",
                "start_date": today.isoformat(),
                "due_date": (today + timedelta(days=4)).isoformat(),
            },
            {
                "id": 11,
                "title": "Delivery",
                "start_date": (today + timedelta(days=5)).isoformat(),
                "due_date": old_deadline.isoformat(),
            },
        ],
        "tasks": [
            {
                "id": 20,
                "title": "Prepare final materials",
                "milestone_id": 11,
                "due_date": old_deadline.isoformat(),
                "status": "in_progress",
                "skipped": False,
                "duration_days": 2,
                "estimated_minutes": 90,
                "depends_on": [],
            }
        ],
        "focus_sessions": [{"irrelevant": "large history omitted"}],
        "chat_history": [{"irrelevant": "conversation omitted"}],
    }
    proposal = {
        "task_dates": {"20": (new_deadline - timedelta(days=1)).isoformat()},
        "explanation": "Proposed dates extend the delivery window.",
    }

    class ReplanClient:
        last_metrics = {}

        def __init__(self):
            self.request = None

        def chat(self, **kwargs):
            self.request = kwargs
            kwargs["on_progress"]({"stage": "generating", "elapsed_seconds": 5})
            return {"role": "assistant", "content": json.dumps(proposal)}

    client = ReplanClient()
    updates = []
    result = propose_replan(
        snapshot,
        new_deadline.isoformat(),
        client=client,
        as_of=today,
        on_progress=updates.append,
    )

    prompt = client.request["messages"][0]["content"]
    assert "focus_sessions" not in prompt
    assert "chat_history" not in prompt
    assert "depends_on" in prompt
    assert "milestone_dates" not in client.request["format"]["properties"]
    assert client.request["stream"] is True
    assert client.request["options"]["num_predict"] <= 2048
    assert updates
    assert result["deadline"] == new_deadline.isoformat()
    assert result["milestone_dates"]["11"]["due_date"] == new_deadline.isoformat()
    lengths = [
        (
            date.fromisoformat(window["due_date"])
            - date.fromisoformat(window["start_date"])
        ).days
        + 1
        for window in result["milestone_dates"].values()
    ]
    assert max(lengths) - min(lengths) <= 1


def test_shortened_deadline_keeps_completed_task_and_fits_in_progress_work():
    from pawgress.planner import propose_replan

    today = date.today()
    old_deadline = today + timedelta(days=20)
    new_deadline = today + timedelta(days=10)
    completed_due = (today + timedelta(days=2)).isoformat()
    snapshot = {
        "project": {
            "id": 8,
            "display_name": "Class project",
            "goal": "Finish the class project",
            "start_date": today.isoformat(),
            "deadline": old_deadline.isoformat(),
        },
        "milestones": [
            {
                "id": 30,
                "title": "Research",
                "start_date": today.isoformat(),
                "due_date": (today + timedelta(days=9)).isoformat(),
            },
            {
                "id": 31,
                "title": "Final delivery",
                "start_date": (today + timedelta(days=10)).isoformat(),
                "due_date": old_deadline.isoformat(),
            },
        ],
        "tasks": [
            {
                "id": 40,
                "title": "Complete research",
                "milestone_id": 30,
                "due_date": completed_due,
                "status": "done",
                "skipped": False,
                "duration_days": 1,
                "depends_on": [],
            },
            {
                "id": 41,
                "title": "Submit final work",
                "milestone_id": 31,
                "due_date": old_deadline.isoformat(),
                "status": "in_progress",
                "skipped": False,
                "duration_days": 1,
                "depends_on": [],
            },
        ],
    }
    proposal = {
        "task_dates": {"41": (today + timedelta(days=9)).isoformat()},
        "explanation": "Proposed dates fit the shorter deadline.",
    }

    class ReplanClient:
        last_metrics = {}

        def chat(self, **kwargs):
            return {"role": "assistant", "content": json.dumps(proposal)}

    result = propose_replan(
        snapshot,
        new_deadline.isoformat(),
        client=ReplanClient(),
        as_of=today,
    )

    assert result["task_dates"] == proposal["task_dates"]
    assert "40" not in result["task_dates"]
    assert snapshot["tasks"][0]["due_date"] == completed_due
    assert snapshot["tasks"][0]["status"] == "done"
    assert snapshot["tasks"][1]["status"] == "in_progress"
    assert result["milestone_dates"]["31"]["due_date"] == new_deadline.isoformat()
    milestone_lengths = [
        (
            date.fromisoformat(window["due_date"])
            - date.fromisoformat(window["start_date"])
        ).days
        + 1
        for window in result["milestone_dates"].values()
    ]
    assert max(milestone_lengths) - min(milestone_lengths) <= 1


def test_shortening_deadline_is_rejected_if_it_would_move_completed_work():
    from pawgress.planner import PlanValidationError, propose_replan

    today = date.today()
    snapshot = {
        "project": {
            "id": 9,
            "display_name": "Locked work",
            "goal": "Preserve completed work",
            "start_date": today.isoformat(),
            "deadline": (today + timedelta(days=30)).isoformat(),
        },
        "milestones": [
            {
                "id": 50,
                "title": "Completed phase",
                "start_date": today.isoformat(),
                "due_date": (today + timedelta(days=30)).isoformat(),
            }
        ],
        "tasks": [
            {
                "id": 60,
                "title": "Already completed",
                "milestone_id": 50,
                "due_date": (today + timedelta(days=15)).isoformat(),
                "status": "done",
                "skipped": False,
                "duration_days": 1,
                "depends_on": [],
            }
        ],
    }

    class NeverCalled:
        def chat(self, **kwargs):
            pytest.fail("A conflicting completed task must be detected before calling the model.")

    with pytest.raises(PlanValidationError, match="saved task date was kept unchanged"):
        propose_replan(
            snapshot,
            (today + timedelta(days=10)).isoformat(),
            client=NeverCalled(),
            as_of=today,
        )
