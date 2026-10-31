"""Click-through checks with real SQLite; model calls are explicitly stubbed offline."""

import time
from copy import deepcopy
from datetime import date, timedelta

import pytest

import agent
import planner
from tests.helpers import button, run_app
from ui_backend import Workspace


@pytest.fixture
def workspace(monkeypatch, tmp_path):
    path = tmp_path / "app.sqlite3"
    monkeypatch.setenv("PAWGRESS_DB_PATH", str(path))
    monkeypatch.setenv("PAWGRESS_TIMEZONE", "America/Los_Angeles")
    return Workspace(path)


def scenes(app):
    return [item.value for item in app.get("html") if "data-pet-state=" in item.value]


def save_example(app):
    button(app, "Explore with an example").click().run()
    assert not app.exception
    app.checkbox[0].check()
    button(app, "Save plan").click().run()
    assert not app.exception


def test_saved_journey_status_focus_and_refresh_use_real_database(workspace):
    app = run_app()
    save_example(app)
    saved = workspace.list_projects()
    assert len(saved) == 1
    project_id = saved[0]["id"]
    snapshot = workspace.snapshot(project_id)
    assert len(snapshot["milestones"]) == 3
    assert len(snapshot["tasks"]) == 6
    assert saved[0]["display_name"] == "Website launch"
    assert saved[0]["plan_source"] == "example"
    assert any(item.value == "Saved timeline" for item in app.subheader)
    assert all('data-pet-state="idle"' in html for html in scenes(app))

    task_id = snapshot["tasks"][0]["id"]
    app.selectbox(key=f"task_status_{project_id}_{task_id}").select("blocked")
    app.button(key=f"update_{task_id}").click().run()
    assert not app.exception
    assert workspace.snapshot(project_id)["tasks"][0]["status"] == "blocked"
    assert workspace.assessment(project_id)["status"] == "at_risk"

    button(app, "Start focus session").click().run()
    assert not app.exception
    active = workspace.active_focus()
    assert active["task_id"] == task_id
    assert any('data-pet-state="focusing"' in html for html in scenes(app))

    # A new Streamlit session must recover the actual persisted timer.
    app = run_app()
    assert workspace.active_focus() == active
    assert any('data-pet-state="focusing"' in html for html in scenes(app))
    time.sleep(1.05)
    app.run()
    assert not button(app, "End focus session").disabled
    button(app, "End focus session").click().run()
    assert not app.exception
    assert workspace.active_focus() is None
    finished = workspace.snapshot(project_id)
    assert len(finished["focus_sessions"]) == 1
    assert finished["focus_sessions"][0]["duration_seconds"] >= 1
    assert finished["tasks"][0]["status"] == "blocked"
    assert workspace.assessment(project_id)["completed_tasks"] == 0
    assert workspace.companion(project_id)["treats"] == 0
    assert any('data-pet-state="session_finished"' in html for html in scenes(app))

    app.run()
    assert len(workspace.list_projects()) == 1
    assert len(workspace.snapshot(project_id)["focus_sessions"]) == 1
    button(app, "Back to idle").click().run()
    assert all('data-pet-state="idle"' in html for html in scenes(app))

    # Completion is an explicit action, separate from ending focus.
    app.selectbox(key=f"task_status_{project_id}_{task_id}").select("done")
    app.button(key=f"update_{task_id}").click().run()
    assert not app.exception
    assert workspace.assessment(project_id)["completed_tasks"] == 1
    assert workspace.companion(project_id)["treats"] == 1
    reloaded = run_app()
    assert reloaded.selectbox(key="project_picker").value == project_id
    assert workspace.snapshot(project_id)["tasks"][0]["status"] == "done"
    assert len(workspace.snapshot(project_id)["focus_sessions"]) == 1


def test_review_requires_approval_and_rejects_dates_without_losing_draft(workspace):
    app = run_app()
    button(app, "Explore with an example").click().run()
    token = app.session_state.draft["token"]
    original_date = app.date_input(key=f"m_due_{token}_0").value
    assert not workspace.list_projects()
    assert app.info[0].value.startswith("Example plan")

    button(app, "Save plan").click().run()
    assert not app.exception
    assert app.warning[0].value == "Review the plan and check the confirmation before saving."
    assert not workspace.list_projects()

    # The milestone date cannot precede the tasks already in the review table.
    app.date_input(key=f"m_due_{token}_0").set_value(original_date - timedelta(days=1))
    app.checkbox[0].check()
    button(app, "Save plan").click().run()
    assert not app.exception
    assert any("after its milestone" in item.value for item in app.error)
    assert app.session_state.draft["token"] == token
    assert app.date_input(key=f"m_due_{token}_0").value == original_date - timedelta(days=1)
    assert not workspace.list_projects()

    app.date_input(key=f"m_due_{token}_0").set_value(original_date)
    button(app, "Save plan").click().run()
    assert not app.exception
    assert len(workspace.list_projects()) == 1
    app.run()
    assert len(workspace.list_projects()) == 1


def test_model_outage_preserves_goal_and_does_not_invent_a_plan(workspace, monkeypatch):
    calls = []

    def unavailable_model(goal, deadline, **kwargs):
        calls.append((goal, deadline))
        raise ConnectionError("Offline test: model unavailable")

    monkeypatch.setattr(planner, "generate_plan", unavailable_model)
    app = run_app()
    button(app, "New project").click().run()
    app.text_input(key="goal_title").set_value("Launch the portfolio")
    app.text_area(key="goal_text").set_value("Publish a portfolio with three case studies.")
    deadline = date.today() + timedelta(days=30)
    app.date_input(key="goal_deadline").set_value(deadline)
    button(app, "Generate plan").click().run()

    assert not app.exception
    assert len(calls) == 1
    assert calls[0][1] == deadline.isoformat()
    assert app.text_input(key="goal_title").value == "Launch the portfolio"
    assert app.text_area(key="goal_text").value == "Publish a portfolio with three case studies."
    assert app.date_input(key="goal_deadline").value == deadline
    assert any("couldn’t reach the local model" in item.value for item in app.error)
    assert "draft" not in app.session_state
    assert not workspace.list_projects()


def test_generated_plan_is_reviewed_before_save(workspace, monkeypatch):
    calls = []
    due = (date.today() + timedelta(days=10)).isoformat()
    test_plan = {
        "milestones": [
            {
                "title": "Prepare the launch",
                "due_date": due,
                "tasks": [{"title": "Write the launch page", "due_date": due}],
            }
        ]
    }

    def deterministic_test_model(goal, deadline, **kwargs):
        calls.append((goal, deadline, kwargs))
        return planner.validate_plan(test_plan, deadline)

    monkeypatch.setattr(planner, "generate_plan", deterministic_test_model)
    app = run_app()
    button(app, "New project").click().run()
    app.text_input(key="goal_title").set_value("Independent product launch")
    app.text_area(key="goal_text").set_value("Launch my independent product.")
    button(app, "Generate plan").click().run()
    assert not app.exception
    assert len(calls) == 1
    assert calls[0][0] == "Launch my independent product."
    assert calls[0][2]["start_date"] >= date.today().isoformat()
    assert app.session_state.draft["source"] == "ai"
    assert not workspace.list_projects()
    assert any("Check the steps and dates before saving" in item.value for item in app.caption)

    app.checkbox[0].check()
    button(app, "Save plan").click().run()
    assert not app.exception
    project = workspace.list_projects()[0]
    snapshot = workspace.snapshot(project["id"])
    assert project["display_name"] == "Independent product launch"
    assert project["plan_source"] == "ai"
    assert snapshot["project"]["goal"] == "Launch my independent product."
    assert snapshot["tasks"][0]["title"] == "Write the launch page"
    assert snapshot["tasks"][0]["status"] == "not_started"
    assert len(calls) == 1


def test_chat_retry_reads_saved_data_without_duplicate_message_or_schedule_change(
    workspace, monkeypatch
):
    calls = []

    def deterministic_test_agent(project_id, prompt, *, schedule_reader, **kwargs):
        snapshot = schedule_reader(project_id)
        calls.append(snapshot)
        if len(calls) == 1:
            raise agent.AgentError(
                "model_unavailable", "Offline test: model unavailable. Please retry."
            )
        return {
            "answer": "Your saved task needs attention because it is blocked.",
            "activity": [{"event": "tool_result", "data_source": snapshot["data_source"]}],
            "model": "offline-test-stub",
            "elapsed_seconds": 0,
        }

    monkeypatch.setattr(agent, "ask_project_agent", deterministic_test_agent)
    app = run_app()
    save_example(app)
    project_id = workspace.list_projects()[0]["id"]
    task_id = workspace.snapshot(project_id)["tasks"][0]["id"]
    app.selectbox(key=f"task_status_{project_id}_{task_id}").select("blocked")
    app.button(key=f"update_{task_id}").click().run()
    before = workspace.snapshot(project_id)

    button(app, "Progress").click().run()
    assert not app.exception
    assert len(calls) == 1
    assert calls[0]["data_source"] == "team_database"
    assert "blocked" in calls[0]["reason"]
    assert len(workspace.chat_history(project_id)) == 1
    assert any("Offline test: model unavailable" in item.value for item in app.warning)

    button(app, "Retry last message").click().run()
    assert not app.exception
    history = workspace.chat_history(project_id)
    assert [message["role"] for message in history] == ["user", "assistant"]
    assert history[0]["content"] == "Am I on track?"
    assert history[1]["activity"]["model"] == "offline-test-stub"
    assert len(calls) == 2
    assert not app.warning
    assert workspace.snapshot(project_id) == before
    restarted = run_app()
    assert any("blocked" in item.value for item in restarted.markdown)
    assert len(workspace.chat_history(project_id)) == 2


def test_planning_client_adds_constraints_without_mutating_shared_schema_or_goal(monkeypatch):
    calls = []
    response = {"message": {"content": '{"milestones": []}'}}

    def parent_chat(self, **kwargs):
        calls.append(kwargs)
        return response

    monkeypatch.setattr(planner.OllamaClient, "chat", parent_chat)
    original_schema = deepcopy(planner.PLAN_SCHEMA)
    goal = "Goal: Launch an accessible portfolio for independent illustrators."
    messages = [{"role": "user", "content": goal}]
    client = planner.PlanningClient(host="http://127.0.0.1:11434")
    for _ in range(2):
        assert (
            client.chat(
                model="test-model",
                messages=messages,
                format=planner.PLAN_SCHEMA,
                options={"temperature": 0},
                think=True,
            )
            is response
        )

    assert planner.PLAN_SCHEMA == original_schema
    assert messages == [{"role": "user", "content": goal}]
    for call in calls:
        assert call["think"] is False
        assert call["model"] == "test-model"
        assert call["options"] == {"temperature": 0, "num_predict": 1536}
        assert call["stream"] is True
        assert len(call["messages"]) == 2
        assert call["messages"][0]["role"] == "system"
        assert "goal-specific" in call["messages"][0]["content"]
        assert call["messages"][1] == messages[0]
        assert call["format"] is not planner.PLAN_SCHEMA
        milestone = call["format"]["properties"]["milestones"]["items"]
        assert milestone["properties"]["start_day"]["type"] == "integer"
        task = milestone["properties"]["tasks"]["items"]
        assert task["properties"]["day"]["minimum"] == 1


def test_status_cycles_and_project_switch_keep_chat_and_focus_isolated(workspace):
    due = (date.today() + timedelta(days=10)).isoformat()
    ids = []
    for name in ("Alpha", "Beta"):
        project_id = workspace.save_plan(
            f"Launch {name}",
            due,
            {
                "milestones": [
                    {
                        "title": f"Prepare {name}",
                        "due_date": due,
                        "tasks": [{"title": f"Design {name}", "due_date": due}],
                    }
                ]
            },
            title=name,
            source="example",
            draft_token=name,
        )
        workspace.append_chat(project_id, "user", f"Private update for {name} only.")
        ids.append(project_id)
    alpha, beta = ids
    task_id = workspace.snapshot(alpha)["tasks"][0]["id"]
    app = run_app()
    app.selectbox(key="project_picker").select(alpha).run()
    status_key = f"task_status_{alpha}_{task_id}"
    for status in ("blocked", "not_started", "in_progress"):
        app.selectbox(key=status_key).select(status)
        app.button(key=f"update_{task_id}").click().run()
        assert not app.exception
        assert app.selectbox(key=status_key).value == status
        assert workspace.snapshot(alpha)["tasks"][0]["status"] == status

    workspace.update_task(alpha, task_id, "blocked")
    app.run()
    assert app.selectbox(key=status_key).value == "blocked"
    app.selectbox(key=status_key).select("in_progress").run()
    assert workspace.snapshot(alpha)["tasks"][0]["status"] == "blocked"
    assert app.selectbox(key=status_key).value == "in_progress"
    app.button(key=f"update_{task_id}").click().run()
    assert workspace.snapshot(alpha)["tasks"][0]["status"] == "in_progress"

    button(app, "Start focus session").click().run()
    active = workspace.active_focus()
    app.selectbox(key="project_picker").select(beta).run()
    assert not app.exception
    displayed = [item.value for item in app.markdown]
    assert "Private update for Beta only." in displayed
    assert "Private update for Alpha only." not in displayed
    assert app.chat_input[0].key == f"chat_input_{beta}"
    assert workspace.active_focus() == active
    assert all('data-pet-state="idle"' in html for html in scenes(app))
    assert any("another project" in item.value for item in app.info)
    assert not any(item.label == "Start focus session" for item in app.button)
    button(app, "Return to focus").click().run()
    assert app.selectbox(key="project_picker").value == alpha
    assert any('data-pet-state="focusing"' in html for html in scenes(app))
    assert workspace.active_focus() == active


def test_planning_start_day_respects_both_server_and_user_calendar(monkeypatch):
    import app as app_module

    class ServerDate(date):
        @classmethod
        def today(cls):
            return date(2026, 10, 16)

    monkeypatch.setattr(app_module, "date", ServerDate)
    for user_day, earliest in (
        (date(2026, 10, 15), date(2026, 10, 16)),
        (date(2026, 10, 17), date(2026, 10, 17)),
    ):
        monkeypatch.setattr(app_module, "local_today", lambda day=user_day: day)
        assert app_module.planning_start_day() == earliest
