"""Single-request chat and project lifecycle checks against real SQLite and Streamlit."""

import json
from copy import deepcopy
from datetime import date, datetime, timedelta, timezone
from unittest.mock import Mock

import pytest
from streamlit.testing.v1 import AppTest

from pawgress.agent import AgentError, ask_project_agent, check_schedule, fixture_schedule_reader
from pawgress.app import _requested_task_status, _requested_task_statuses
from pawgress.db import PawgressDB
from pawgress.model_client import OllamaClient
from pawgress.ui_backend import Workspace
from tests.helpers import APP, button, navigate, run_app, send_chat


class StreamingClient:
    last_metrics = {"done_reason": "stop", "eval_count": 12}

    def __init__(self):
        self.requests = []

    def chat(self, **kwargs):
        self.requests.append(kwargs)
        kwargs["on_progress"]({"text": "**Next step**\n"})
        kwargs["on_progress"]({"text": "Start with a small draft."})
        return {"content": json.dumps({"answer": "**Next step**\nStart with a small draft."})}


@pytest.mark.parametrize(
    "message",
    [
        "im kinda stuck idk where to start",
        "今天很累，只能做20分钟",
        "what about that one?",
        "can u move my ddl to friday?",
        "hi!",
    ],
)
def test_free_form_chat_is_one_streamed_request_with_fresh_facts(message):
    client, tokens = StreamingClient(), []
    reader = Mock(side_effect=fixture_schedule_reader)
    result = ask_project_agent(
        "at-risk",
        message,
        client=client,
        schedule_reader=reader,
        fast_context=True,
        on_token=tokens.append,
        history=[{"role": "user", "content": "The design task"}],
    )
    reader.assert_called_once_with("at-risk")
    assert len(client.requests) == result["model_requests"] == 1
    request = client.requests[0]
    assert request["stream"] is True and request["think"] is False
    assert request["tools"] == [] and request["options"]["num_predict"] == 768
    assert message in request["messages"][-1]["content"]
    assert request["messages"][-1]["content"] == message
    system = request["messages"][0]["content"]
    assert '"status":"at_risk"' in system
    assert '"prior_user_messages":["The design task"]' in system
    assert "Never claim changes" in request["messages"][0]["content"]
    assert "practical ordered steps" in system
    assert "The chat is open-ended" in system
    assert "**Next step**" in "".join(tokens)
    assert result["first_token_seconds"] is not None
    assert result["answer"].startswith("Demo snapshot")


@pytest.mark.parametrize(
    "message",
    [
        "I finished Draft",
        "I completed the task Draft.",
        "The task Draft is complete",
        "Mark task Draft as finished",
    ],
)
def test_chat_completion_intent_requires_an_exact_saved_task(message):
    tasks = [
        {"id": 1, "title": "Draft"},
        {"id": 2, "title": "Draft campaign"},
    ]
    candidate, status, matches = _requested_task_status(message, tasks)
    assert candidate.casefold() == "draft"
    assert status == "done"
    assert [task["id"] for task in matches] == [1]


@pytest.mark.parametrize(
    "message, expected_status",
    [
        ("Can you mark Prepare final deliverables as in progress?", "in_progress"),
        ("Set Prepare final deliverables to blocked", "blocked"),
        ("Change task Prepare final deliverables to to do", "not_started"),
        ("Prepare final deliverables is done", "done"),
    ],
)
def test_chat_status_commands_match_explicit_task_and_status(message, expected_status):
    tasks = [{"id": 243, "title": "Prepare final deliverables"}]
    title, status, matches = _requested_task_status(message, tasks)
    assert title.casefold() == "prepare final deliverables"
    assert status == expected_status
    assert [task["id"] for task in matches] == [243]


def test_chat_parses_multiple_newline_separated_status_commands():
    tasks = [
        {"id": 245, "title": "Create wireframes for key pages"},
        {"id": 246, "title": "Finalize UI/UX designs"},
    ]
    requests = _requested_task_statuses(
        'mark "Create wireframes for key pages" as complete\n'
        'mark "Finalize UI/UX designs" as complete',
        tasks,
    )
    assert requests is not None
    assert [(item[0], item[1], [task["id"] for task in item[2]]) for item in requests] == [
        ("Create wireframes for key pages", "done", [245]),
        ("Finalize UI/UX designs", "done", [246]),
    ]


def test_chat_completion_intent_does_not_act_on_questions_or_ambiguous_titles():
    tasks = [{"id": 1, "title": "Draft"}, {"id": 2, "title": "Draft"}]
    assert _requested_task_status("Is Draft complete?", tasks) is None
    for question in (
        "what i have done so far",
        "what have I done so far",
        "what have I finished",
        "tell me what I have completed",
        "what should I work on next",
    ):
        assert _requested_task_status(question, tasks) is None
    candidate, status, matches = _requested_task_status("Draft is finished", tasks)
    assert candidate == "Draft"
    assert status == "done"
    assert [task["id"] for task in matches] == [1, 2]
    assert _requested_task_status("I completed Draft campaign", tasks)[2] == []


def test_agent_context_connects_tasks_to_prerequisites_and_required_project_progress():
    snapshot = fixture_schedule_reader("at-risk")
    snapshot["tasks"][1]["skipped"] = True
    snapshot["tasks"][3]["depends_on"] = ["t2"]
    snapshot["tasks"][2]["depends_on"] = ["t1"]

    result = check_schedule("at-risk", lambda _: snapshot)["schedule"]
    tasks = {task["task_id"]: task for task in result["tasks"]}
    assert result["total_tasks"] == 3
    assert result["completed_tasks"] == 1
    assert result["skipped_tasks"] == 1
    assert result["completion_percent"] == 33.3
    assert tasks["t4"]["prerequisite_titles"] == ["Interview classmate A"]
    assert result["next_task"]["task_id"] == "t3"


def test_fast_chat_failure_keeps_context_evidence_and_does_not_accept_partial():
    class BrokenClient(StreamingClient):
        def chat(self, **kwargs):
            kwargs["on_progress"]({"text": "Partial"})
            raise AgentError("incomplete_model_response", "Disconnected")

    with pytest.raises(AgentError) as caught:
        ask_project_agent("at-risk", "help", client=BrokenClient(), fast_context=True)
    assert caught.value.activity[0]["event"] == "context_read"


def test_fast_chat_bounds_history_and_preserves_limited_text_with_partial_flag():
    client = StreamingClient()
    client.last_metrics = {"done_reason": "length"}
    history = [{"role": "user" if i % 2 else "assistant", "content": "x" * 5000} for i in range(10)]
    result = ask_project_agent("at-risk", "help", client=client, history=history, fast_context=True)
    assert result["truncated"] is True
    assert result["model_requests"] == 1
    assert "Start with a small draft" in result["answer"]
    messages = client.requests[0]["messages"]
    assert len(messages) == 2
    assert messages[-1]["content"] == "help"
    assert '"prior_user_messages"' in messages[0]["content"]


@pytest.fixture
def saved_workspace(tmp_path, monkeypatch):
    path = tmp_path / "controls.sqlite3"
    monkeypatch.setenv("PAWGRESS_DB_PATH", str(path))
    ws = Workspace(path)
    start = date.today()
    due = start + timedelta(days=20)
    plan = {
        "milestones": [
            {
                "title": "Build",
                "start_date": start.isoformat(),
                "due_date": due.isoformat(),
                "rationale": "Produce and review.",
                "tasks": [{"title": "Draft", "due_date": due.isoformat()}],
            }
        ]
    }
    pid = ws.save_plan(
        "Ship a project",
        due,
        plan,
        title="Campaign",
        draft_token="controls",
        start_date=start,
        milestone_detail="low",
    )
    return ws, pid


def test_date_edits_preserve_ids_progress_rewards_focus_and_fresh_chat(saved_workspace):
    ws, pid = saved_workspace
    before = ws.snapshot(pid)
    task, phase = before["tasks"][0], before["milestones"][0]
    start = datetime.now(timezone.utc)
    timer = ws.start_focus(pid, task["id"], now=start)
    ws.finish_focus(timer["token"], now=start + timedelta(seconds=65))
    ws.update_task(pid, task["id"], "done")
    rewards = ws.companion(pid)
    old = ws.snapshot(pid)
    later = date.today() + timedelta(days=30)
    ws.update_project_dates(
        pid,
        later,
        milestone_dates={phase["id"]: {"due_date": later}},
    )
    after = Workspace(ws.path).snapshot(pid)
    assert after["project"]["deadline"] == later.isoformat()
    assert after["tasks"][0]["id"] == task["id"]
    assert after["tasks"][0]["completed_at"] == old["tasks"][0]["completed_at"]
    assert after["tasks"][0]["due_date"] == old["tasks"][0]["due_date"]
    assert after["tasks"][0]["status"] == "done"
    assert after["focus_sessions"] == old["focus_sessions"]
    assert ws.companion(pid) == rewards
    assert ws.schedule_reader(str(pid))["deadline"] == later.isoformat()
    assert after["milestones"][0]["rationale"] == phase["rationale"]
    with pytest.raises(ValueError, match="Completed and unnecessary task dates"):
        ws.update_project_dates(
            pid,
            later + timedelta(days=1),
            milestone_dates={phase["id"]: {"due_date": later + timedelta(days=1)}},
            task_dates={task["id"]: later + timedelta(days=1)},
        )
    assert ws.snapshot(pid)["tasks"][0]["due_date"] == old["tasks"][0]["due_date"]


def test_invalid_timeline_or_foreign_id_rolls_back_every_date(saved_workspace):
    ws, pid = saved_workspace
    before = ws.snapshot(pid)
    with pytest.raises(ValueError, match="after the project deadline"):
        ws.update_project_dates(pid, date.today() + timedelta(days=1))
    assert ws.snapshot(pid) == before
    with pytest.raises(ValueError, match="selected project"):
        ws.update_project_dates(
            pid, before["project"]["deadline"], task_dates={99999: date.today()}
        )
    assert ws.snapshot(pid) == before


def test_delete_cascades_metadata_receipts_and_timer_without_affecting_other_project(
    saved_workspace,
):
    ws, pid = saved_workspace
    snapshot = ws.snapshot(pid)
    due = snapshot["project"]["deadline"]
    plan = {
        "milestones": [
            {"title": "Other", "due_date": due, "tasks": [{"title": "Other task", "due_date": due}]}
        ]
    }
    other = ws.save_plan("Keep this", due, plan, draft_token="other")
    ws.append_chat(pid, "user", "hello")
    ws.companion(pid)
    start = datetime.now(timezone.utc)
    timer = ws.start_focus(pid, snapshot["tasks"][0]["id"], now=start)
    ws.finish_focus(timer["token"], now=start + timedelta(seconds=5))
    ws.start_focus(pid, snapshot["tasks"][0]["id"])
    other_before = deepcopy(ws.snapshot(other))
    ws.delete_project(pid)
    assert ws.active_focus() is None
    assert ws.snapshot(other) == other_before
    assert [p["id"] for p in ws.list_projects()] == [other]
    with PawgressDB(ws.path) as db:
        for table in ("milestones", "tasks", "focus_sessions"):
            assert (
                db.connection.execute(
                    f"SELECT count(*) FROM {table} WHERE project_id = ?", (pid,)
                ).fetchone()[0]
                == 0
            )
        keys = [r[0] for r in db.connection.execute("SELECT key FROM pawgress_ui_state")]
        assert not any(k.startswith(f"project:{pid}:") for k in keys)
        assert "draft:controls" not in keys and f"finished_focus:{timer['token']}" not in keys
    with pytest.raises(KeyError):
        ws.delete_project(pid)


def test_streamlit_manual_deadline_adjustment_and_delete_project(saved_workspace):
    ws, pid = saved_workspace
    app = run_app()
    navigate(app, "Project Settings")
    later = date.today() + timedelta(days=25)
    app.date_input(key=f"replan_deadline_{pid}").set_value(later).run()
    phase = ws.snapshot(pid)["milestones"][0]
    task = ws.snapshot(pid)["tasks"][0]
    app.date_input(key=f"manual_phase_end_{pid}_{phase['id']}").set_value(later)
    app.date_input(key=f"manual_task_due_{pid}_{task['id']}").set_value(later)
    button(app, "Save manual deadline and dates").click().run()
    assert not app.exception
    assert ws.snapshot(pid)["project"]["deadline"] == later.isoformat()
    assert button(app, "Delete project").disabled
    app.checkbox(key=f"confirm_delete_{pid}").check().run()
    button(app, "Delete project").click().run()
    assert not app.exception
    assert ws.list_projects() == []
    assert not run_app().exception


def test_manual_deadline_editor_offers_both_safe_adjustment_modes(saved_workspace):
    ws, pid = saved_workspace
    app = run_app()
    navigate(app, "Project Settings")
    mode = app.radio(key=f"deadline_method_{pid}")
    assert mode.options == ["Manual Adjustment", "AI-Assisted Replanning"]
    assert app.date_input(key=f"replan_deadline_{pid}").value == date.fromisoformat(
        ws.snapshot(pid)["project"]["deadline"]
    )
    mode.set_value("AI-Assisted Replanning").run()
    assert button(app, "Generate AI schedule proposal").disabled
    assert not app.exception


def _seed_replan_preview(app, ws, pid, deadline):
    snapshot = ws.snapshot(pid)
    proposal = {
        "deadline": deadline.isoformat(),
        "task_dates": {str(task["id"]): deadline.isoformat() for task in snapshot["tasks"]},
        "milestone_dates": {
            str(phase["id"]): {
                "start_date": phase.get("start_date") or snapshot["project"]["start_date"],
                "due_date": deadline.isoformat(),
            }
            for phase in snapshot["milestones"]
        },
        "explanation": "The preview keeps saved work and shows proposed dates.",
    }
    app.session_state[f"replan_{pid}"] = {
        "proposal": proposal,
        "signature": ws.replan_signature(pid),
    }
    app.run()


def test_ai_replan_preview_requires_explicit_approval(saved_workspace):
    ws, pid = saved_workspace
    before = ws.snapshot(pid)
    later = date.today() + timedelta(days=30)
    app = run_app()
    navigate(app, "Project Settings")
    app.radio(key=f"deadline_method_{pid}").set_value("AI-Assisted Replanning").run()
    app.date_input(key=f"replan_deadline_{pid}").set_value(later).run()
    _seed_replan_preview(app, ws, pid, later)
    apply_button = button(app, "Approve and save revised schedule")
    assert apply_button.disabled
    assert ws.snapshot(pid) == before
    app.checkbox(key=f"approve_replan_{pid}").check().run()
    button(app, "Approve and save revised schedule").click().run()
    assert not app.exception
    assert ws.snapshot(pid)["project"]["deadline"] == later.isoformat()


def test_rejecting_ai_replan_preview_leaves_saved_project_unchanged(saved_workspace):
    ws, pid = saved_workspace
    before = ws.snapshot(pid)
    later = date.today() + timedelta(days=30)
    app = run_app()
    navigate(app, "Project Settings")
    app.radio(key=f"deadline_method_{pid}").set_value("AI-Assisted Replanning").run()
    app.date_input(key=f"replan_deadline_{pid}").set_value(later).run()
    _seed_replan_preview(app, ws, pid, later)
    app.button(key=f"reject_replan_{pid}").click().run()
    assert not app.exception
    assert ws.snapshot(pid) == before


def test_delete_rolls_back_rows_and_metadata_when_timer_cleanup_fails(saved_workspace, monkeypatch):
    import sqlite3

    ws, pid = saved_workspace
    before = ws.snapshot(pid)
    ws.append_chat(pid, "user", "Keep if deletion fails")
    active = ws.start_focus(pid, before["tasks"][0]["id"])
    original = ws._put

    def fail_timer(db, key, value):
        if key == "active_focus":
            raise sqlite3.OperationalError("Injected cleanup failure")
        return original(db, key, value)

    monkeypatch.setattr(ws, "_put", fail_timer)
    with pytest.raises(sqlite3.OperationalError):
        ws.delete_project(pid)
    assert ws.snapshot(pid) == before
    assert ws.active_focus() == active
    assert ws.chat_history(pid)[0]["content"] == "Keep if deletion fails"


def test_streamlit_natural_sentence_streams_and_saves_one_reply(saved_workspace, monkeypatch):
    ws, pid = saved_workspace
    calls = []

    def chat(self, **kwargs):
        calls.append(kwargs)
        kwargs["on_progress"]({"text": "**Small step**\n"})
        kwargs["on_progress"]({"text": "Write one sentence for your draft."})
        return {
            "content": json.dumps({"answer": "**Small step**\nWrite one sentence for your draft."})
        }

    monkeypatch.setattr(OllamaClient, "chat", chat)
    before = ws.snapshot(pid)
    app = run_app()
    send_chat(app, "im tired today only got 20mins, what can i do?")
    assert not app.exception
    assert len(calls) == 1 and calls[0]["stream"] is True
    assert calls[0]["messages"][-1]["content"] == "im tired today only got 20mins, what can i do?"
    assert "Response preference:" in calls[0]["messages"][0]["content"]
    history = ws.chat_history(pid)
    assert [m["role"] for m in history] == ["user", "assistant"]
    assert history[1]["content"].startswith("**Small step**")
    assert history[1]["activity"]["model_requests"] == 1
    assert ws.snapshot(pid) == before


def test_default_chat_no_longer_requires_a_model_tool_request():
    client = StreamingClient()
    result = ask_project_agent("at-risk", "what should i focus on?", client=client)
    assert result["mode"] == "verified_context_chat"
    assert result["model_requests"] == 1
    assert client.requests[0]["tools"] == []


def test_existing_project_editor_changes_content_dates_and_survives_restart(saved_workspace):
    ws, pid = saved_workspace
    task = ws.snapshot(pid)["tasks"][0]
    phase = ws.snapshot(pid)["milestones"][0]
    ws.update_task(pid, task["id"], "done")
    before = ws.snapshot(pid)
    rewards = ws.companion(pid)
    app = run_app()
    button(app, "Edit selected project").click().run()
    assert not app.exception
    assert app.radio(key="navigation").value == "Project Settings"
    app.text_input(key=f"edit_title_{pid}").set_value("Revised campaign")
    app.text_area(key=f"edit_goal_{pid}").set_value("Launch the revised campaign with no meetings")
    app.text_input(key=f"edit_phase_title_{pid}_{phase['id']}").set_value("Prepare campaign")
    app.text_input(key=f"edit_phase_reason_{pid}_{phase['id']}").set_value("Write and check copy")
    app.text_input(key=f"edit_task_title_{pid}_{task['id']}").set_value("Write campaign copy")
    button(app, "Save project changes").click().run()
    assert not app.exception
    saved = Workspace(ws.path).snapshot(pid)
    assert saved["project"]["display_name"] == "Revised campaign"
    assert saved["project"]["goal"] == "Launch the revised campaign with no meetings"
    assert saved["project"]["deadline"] == before["project"]["deadline"]
    assert saved["milestones"][0]["title"] == "Prepare campaign"
    assert saved["tasks"][0]["title"] == "Write campaign copy"
    assert saved["tasks"][0]["id"] == task["id"]
    assert saved["tasks"][0]["status"] == "done"
    assert saved["tasks"][0]["completed_at"] == before["tasks"][0]["completed_at"]
    assert ws.companion(pid) == rewards
    assert ws.schedule_reader(str(pid))["project_goal"] == saved["project"]["goal"]
    reloaded = run_app()
    navigate(reloaded, "Project Settings")
    assert reloaded.text_input(key=f"edit_title_{pid}").value == "Revised campaign"


def test_legacy_project_without_start_dates_can_be_edited(tmp_path, monkeypatch):
    path = tmp_path / "legacy.sqlite3"
    monkeypatch.setenv("PAWGRESS_DB_PATH", str(path))
    due = date.today() + timedelta(days=20)
    with PawgressDB(path) as db:
        pid = db.create_project_with_plan(
            "Legacy goal",
            due,
            [
                {
                    "title": "Legacy phase",
                    "due_date": due,
                    "tasks": [{"title": "Legacy task", "due_date": due}],
                }
            ],
        )
    app = run_app()
    button(app, "Edit selected project").click().run()
    app.text_input(key=f"edit_title_{pid}").set_value("Renamed legacy project")
    button(app, "Save project changes").click().run()
    assert not app.exception
    project = Workspace(path).snapshot(pid)["project"]
    assert project["display_name"] == "Renamed legacy project"
    assert project["start_date"] is None


def test_content_edits_roll_back_with_invalid_dates_and_foreign_records(saved_workspace):
    ws, pid = saved_workspace
    before = ws.snapshot(pid)
    with pytest.raises(ValueError):
        ws.update_project(
            pid, title="Should not save", goal="Should not save", deadline=date.today()
        )
    assert ws.snapshot(pid) == before
    with pytest.raises(ValueError, match="selected project"):
        ws.update_project(pid, title="Should not save", task_changes={99999: {"title": "Foreign"}})
    assert ws.snapshot(pid) == before
    with pytest.raises(ValueError, match="nonempty"):
        ws.update_project(pid, goal="   ")
    assert ws.snapshot(pid) == before


def test_editor_metadata_failure_rolls_back_canonical_changes(saved_workspace, monkeypatch):
    import sqlite3

    ws, pid = saved_workspace
    before = ws.snapshot(pid)

    def fail(*args):
        raise sqlite3.OperationalError("Injected metadata failure")

    monkeypatch.setattr(ws, "_put", fail)
    with pytest.raises(sqlite3.OperationalError):
        ws.update_project(pid, title="New name", goal="New goal")
    assert ws.snapshot(pid) == before


def test_identical_unanswered_chat_messages_are_not_duplicated(saved_workspace):
    ws, pid = saved_workspace
    first = ws.append_chat(pid, "user", "What next?")
    second = ws.append_chat(pid, "user", "What next?")
    assert first == second
    assert len(ws.chat_history(pid)) == 1
    ws.append_chat(pid, "assistant", "Write a draft")
    ws.append_chat(pid, "user", "What next?")
    assert len(ws.chat_history(pid)) == 3


def test_repeated_quick_action_retries_without_duplicate_user_message(saved_workspace, monkeypatch):
    ws, pid = saved_workspace
    calls = []

    def chat(self, **kwargs):
        calls.append(kwargs)
        if len(calls) < 3:
            raise AgentError("model_unavailable", "Offline test outage")
        return {"content": json.dumps({"answer": "Start with the draft"})}

    monkeypatch.setattr(OllamaClient, "chat", chat)
    app = run_app()
    button(app, "Deadline soon").click().run()
    button(app, "Deadline soon").click().run()
    assert not app.exception
    assert len(ws.chat_history(pid)) == 1
    button(app, "Retry last message").click().run()
    assert not app.exception
    assert [m["role"] for m in ws.chat_history(pid)] == ["user", "assistant"]
    assert len(calls) == 3


def test_natural_progress_question_is_answered_by_agent_not_task_command(
    saved_workspace, monkeypatch
):
    ws, pid = saved_workspace
    before = [(task["id"], task["status"]) for task in ws.snapshot(pid)["tasks"]]
    calls = []

    def chat(self, **kwargs):
        calls.append(kwargs)
        return {"content": json.dumps({"answer": "Here are your completed tasks so far."})}

    monkeypatch.setattr(OllamaClient, "chat", chat)
    app = run_app()
    send_chat(app, "what i have done so far")

    assert not app.exception
    assert calls
    assert calls[0]["messages"][-1]["content"] == "what i have done so far"
    assert "natural phrasings" in calls[0]["messages"][0]["content"]
    assert "done so far" in calls[0]["messages"][0]["content"]
    assert [(task["id"], task["status"]) for task in ws.snapshot(pid)["tasks"]] == before
    assert ws.chat_history(pid)[-1]["content"] == "Here are your completed tasks so far."


def test_chat_can_reopen_a_completed_task_as_in_progress_and_timeline_stays_synced(
    saved_workspace, monkeypatch
):
    ws, _ = saved_workspace
    start = date.today()
    due = start + timedelta(days=20)
    pid = ws.save_plan(
        "Prepare project deliverables",
        due,
        {
            "milestones": [
                {
                    "title": "Final review",
                    "start_date": start.isoformat(),
                    "due_date": due.isoformat(),
                    "tasks": [{"title": "Prepare final deliverables", "due_date": due.isoformat()}],
                }
            ]
        },
        title="Deliverables project",
        draft_token="deliverables-status-update",
        start_date=start,
    )
    task = ws.snapshot(pid)["tasks"][0]
    ws.update_task(pid, task["id"], "done")
    earned_before = ws.companion(pid)["treats"]

    def chat(self, **kwargs):
        pytest.fail("An explicit status request should use the saved task controls directly.")

    monkeypatch.setattr(OllamaClient, "chat", chat)
    app = run_app()
    send_chat(app, "Can you mark Prepare final deliverables as in progress?")

    assert not app.exception
    assert ws.snapshot(pid)["tasks"][0]["status"] == "in_progress"
    assert ws.companion(pid)["treats"] == earned_before
    reply = ws.chat_history(pid)[-1]["content"]
    assert reply == "Updated — **Prepare final deliverables** is now **In progress**."
    assert "task_id" not in reply and "dependency" not in reply.lower()

    navigate(app, "Timeline & Focus")
    assert app.selectbox(key=f"task_status_{pid}_{task['id']}").value == "in_progress"


def test_pet_chat_marks_the_exact_selected_project_task_complete(saved_workspace, monkeypatch):
    ws, other_project_id = saved_workspace
    due = date.today() + timedelta(days=24)
    target_id = ws.save_plan(
        "Ship a project",
        due,
        {
            "milestones": [
                {
                    "title": "Build",
                    "start_date": date.today().isoformat(),
                    "due_date": due.isoformat(),
                    "tasks": [{"title": "Draft", "due_date": due.isoformat()}],
                }
            ]
        },
        title="Selected campaign",
        draft_token="selected-campaign",
        start_date=date.today(),
    )

    def chat(self, **kwargs):
        pytest.fail("An exact completion command should not wait for an AI model response.")

    monkeypatch.setattr(OllamaClient, "chat", chat)
    app = run_app()
    send_chat(app, "I finished Draft")

    assert not app.exception
    assert ws.snapshot(target_id)["tasks"][0]["status"] == "done"
    assert ws.snapshot(other_project_id)["tasks"][0]["status"] == "not_started"
    assert ws.companion(target_id)["treats"] == 1
    assert [message["role"] for message in ws.chat_history(target_id)] == ["user", "assistant"]
    reply = ws.chat_history(target_id)[-1]["content"]
    assert "I marked **Draft** complete" in reply
    assert "1/1 required tasks** (100%)" in reply
    assert "earned 1 treat" in reply


def test_pet_chat_completes_two_named_tasks_and_updates_timeline_in_same_render(
    saved_workspace, monkeypatch
):
    ws, _ = saved_workspace
    start = date.today()
    due = start + timedelta(days=14)
    project_id = ws.save_plan(
        "Design the project interface",
        due,
        {
            "milestones": [
                {
                    "title": "Interface design",
                    "start_date": start.isoformat(),
                    "due_date": due.isoformat(),
                    "tasks": [
                        {
                            "title": "Create wireframes for key pages",
                            "due_date": (start + timedelta(days=3)).isoformat(),
                        },
                        {
                            "title": "Finalize UI/UX designs",
                            "due_date": (start + timedelta(days=5)).isoformat(),
                            "depends_on": ["Create wireframes for key pages"],
                        },
                        {"title": "Review the final prototype", "due_date": due.isoformat()},
                    ],
                }
            ]
        },
        title="Interface design project",
        draft_token="chat-multi-complete",
        start_date=start,
    )

    def chat(self, **kwargs):
        pytest.fail("Exact task completion commands should not call the language model.")

    monkeypatch.setattr(OllamaClient, "chat", chat)
    app = run_app()
    navigate(app, "Timeline & Focus")
    send_chat(
        app,
        'mark "Create wireframes for key pages" as complete\n'
        'mark "Finalize UI/UX designs" as complete',
    )

    assert not app.exception
    tasks = {task["title"]: task for task in ws.snapshot(project_id)["tasks"]}
    assert tasks["Create wireframes for key pages"]["status"] == "done"
    assert tasks["Finalize UI/UX designs"]["status"] == "done"
    wireframe_id = tasks["Create wireframes for key pages"]["id"]
    design_id = tasks["Finalize UI/UX designs"]["id"]
    assert app.selectbox(key=f"task_status_{project_id}_{wireframe_id}").value == "done"
    assert app.selectbox(key=f"task_status_{project_id}_{design_id}").value == "done"
    reply = ws.chat_history(project_id)[-1]["content"]
    assert "Create wireframes for key pages" in reply
    assert "Finalize UI/UX designs" in reply
    assert "2/3 required tasks" in reply


def test_fresh_session_restores_project_and_section_from_url(saved_workspace):
    _, project_id = saved_workspace
    app = AppTest.from_file(str(APP))
    app.query_params["route"] = "project"
    app.query_params["project"] = str(project_id)
    app.query_params["section"] = "Timeline & Focus"
    app.run()

    assert not app.exception
    assert app.radio(key="navigation").value == "Timeline & Focus"
    assert app.query_params["project"] == str(project_id)
    assert app.query_params["route"] == "project"


def test_pet_chat_completion_does_not_override_unmet_prerequisites(saved_workspace, monkeypatch):
    ws, _ = saved_workspace
    start = date.today()
    due = start + timedelta(days=20)
    pid = ws.save_plan(
        "Prepare and publish a campaign",
        due,
        {
            "milestones": [
                {
                    "title": "Launch",
                    "start_date": start.isoformat(),
                    "due_date": due.isoformat(),
                    "tasks": [
                        {"title": "Research", "due_date": (start + timedelta(days=1)).isoformat()},
                        {
                            "title": "Publish",
                            "due_date": (start + timedelta(days=2)).isoformat(),
                            "depends_on": ["Research"],
                        },
                    ],
                }
            ]
        },
        title="Dependency check",
        draft_token="dependency-check",
        start_date=start,
    )
    calls = []

    def chat(self, **kwargs):
        calls.append(kwargs)
        return {"content": json.dumps({"answer": "This should not be called."})}

    monkeypatch.setattr(OllamaClient, "chat", chat)
    app = run_app()
    send_chat(app, "I finished Publish")

    assert not app.exception
    saved = ws.snapshot(pid)
    assert [task["status"] for task in saved["tasks"]] == ["not_started", "not_started"]
    assert ws.companion(pid)["treats"] == 0
    assert not calls
    assert "Complete or skip prerequisite(s) first: Research" in ws.chat_history(pid)[-1]["content"]
    assert "I haven’t changed anything" in ws.chat_history(pid)[-1]["content"]


def test_empty_budget_response_gets_one_concise_retry_using_same_fresh_context():
    class EmptyFirst(StreamingClient):
        def chat(self, **kwargs):
            if not self.requests:
                self.requests.append(kwargs)
                self.last_metrics = {"done_reason": "length", "eval_count": 768}
                return {"content": ""}
            self.last_metrics = {"done_reason": "stop", "eval_count": 12}
            return super().chat(**kwargs)

    client = EmptyFirst()
    reader = Mock(side_effect=fixture_schedule_reader)
    result = ask_project_agent(
        "at-risk",
        "what is my next step",
        client=client,
        schedule_reader=reader,
        history=[{"role": "user", "content": "Old question"}],
    )
    assert result["model_requests"] == 2 and result["truncated"] is False
    assert len(client.requests[1]["messages"]) == 2
    assert client.requests[1]["messages"][-1]["content"] == "what is my next step"
    assert "at most two short sentences" in client.requests[1]["messages"][0]["content"]
    assert result["attempt_metrics"][0]["done_reason"] == "length"
    reader.assert_called_once_with("at-risk")


def test_empty_budget_recovery_is_bounded_and_does_not_blame_user_question():
    class AlwaysEmpty(StreamingClient):
        last_metrics = {"done_reason": "length"}

        def chat(self, **kwargs):
            self.requests.append(kwargs)
            return {"content": ""}

    client = AlwaysEmpty()
    with pytest.raises(AgentError, match="did not produce a usable final answer") as caught:
        ask_project_agent("at-risk", "what is my next step", client=client)
    assert len(client.requests) == 2
    assert "more specific" not in str(caught.value)


def test_old_repeated_question_history_is_not_repeated_in_current_model_input():
    client = StreamingClient()
    history = [{"role": "assistant", "content": "Earlier advice"}] + [
        {"role": "user", "content": "what is my next step"} for _ in range(3)
    ]
    ask_project_agent("at-risk", "what is my next step", client=client, history=history)
    messages = client.requests[0]["messages"]
    assert sum(m["content"] == "what is my next step" for m in messages) == 1
    assert len(messages) == 2


def test_agent_002_saved_changes_override_old_answer_in_same_and_fresh_conversations(
    saved_workspace,
):
    ws, pid = saved_workspace
    task = ws.snapshot(pid)["tasks"][0]
    question = "Is Draft complete?"
    old_context = check_schedule(str(pid), ws.schedule_reader)
    ws.append_chat(pid, "user", question)
    ws.append_chat(
        pid,
        "assistant",
        "Draft is unfinished.",
        activity={"events": [{"event": "context_read", "result": old_context}]},
    )
    ws.update_task(pid, task["id"], "done")

    requests = []

    class CurrentFactsClient:
        last_metrics = {"done_reason": "stop"}

        def chat(self, **kwargs):
            requests.append(kwargs)
            return {"content": json.dumps({"answer": "Draft is complete."})}

    same_conversation = ask_project_agent(
        str(pid),
        question,
        schedule_reader=ws.schedule_reader,
        client=CurrentFactsClient(),
        history=ws.chat_history(pid),
    )
    fresh_conversation = ask_project_agent(
        str(pid),
        question,
        schedule_reader=ws.schedule_reader,
        client=CurrentFactsClient(),
        history=[],
    )

    assert same_conversation["answer"] == fresh_conversation["answer"] == "Draft is complete."
    assert len(requests) == 2
    for request in requests:
        system = request["messages"][0]["content"]
        assert '"status":"done"' in system
        assert "Draft is unfinished" not in system
        assert request["messages"][-1]["content"] == question


def test_agent_003_008_near_duplicate_to_a_different_question_is_retried_without_history():
    history = [
        {"role": "user", "content": "Am I on track?"},
        {
            "role": "assistant",
            "content": "The project is on track. Start with the Draft task.",
        },
    ]

    class RetryDistinctAnswer(StreamingClient):
        def chat(self, **kwargs):
            self.requests.append(kwargs)
            content = (
                "The project remains on track. Start with the Draft task."
                if len(self.requests) == 1
                else "The Draft task is unfinished. Start by writing one sentence."
            )
            return {"content": json.dumps({"answer": content})}

    client = RetryDistinctAnswer()
    result = ask_project_agent(
        "at-risk", "Which unfinished task should I do?", client=client, history=history
    )

    assert result["model_requests"] == 2
    assert result["answer"].endswith("The Draft task is unfinished. Start by writing one sentence.")
    retry_system = client.requests[1]["messages"][0]["content"]
    assert "Your previous answer repeated an earlier response" in retry_system
    assert '"prior_user_messages":[]' in retry_system
    assert client.requests[1]["messages"][-1]["content"] == "Which unfinished task should I do?"


def test_unresolved_repeated_answer_is_not_returned_as_a_success():
    history = [
        {"role": "user", "content": "Am I on track?"},
        {"role": "assistant", "content": "The project is on track. Start with the Draft task."},
    ]

    class AlwaysRepeats(StreamingClient):
        def chat(self, **kwargs):
            self.requests.append(kwargs)
            return {
                "content": json.dumps(
                    {"answer": "The project remains on track. Start with the Draft task."}
                )
            }

    client = AlwaysRepeats()
    with pytest.raises(AgentError, match="without repeating an earlier reply") as caught:
        ask_project_agent(
            "at-risk", "Which unfinished task should I do?", client=client, history=history
        )
    assert caught.value.code == "repeated_answer"
    assert len(client.requests) == 2


def test_follow_up_keeps_the_referenced_turn_but_marks_it_as_context_only():
    history = [
        {"role": "user", "content": "Which task should I do next?"},
        {"role": "assistant", "content": "Start with the Design task."},
    ]
    client = StreamingClient()
    ask_project_agent("at-risk", "When is that due?", client=client, history=history)

    system = client.requests[0]["messages"][0]["content"]
    assert '"prior_assistant_reply_for_reference_only":"Start with the Design task."' in system
    assert client.requests[0]["messages"][-1]["content"] == "When is that due?"


def test_agent_004_and_same_named_tasks_stay_scoped_to_the_selected_project(saved_workspace):
    ws, first_id = saved_workspace
    start = date.today()
    due = start + timedelta(days=20)
    second_id = ws.save_plan(
        "Prepare a separate launch",
        due,
        {
            "milestones": [
                {
                    "title": "Build",
                    "start_date": start.isoformat(),
                    "due_date": due.isoformat(),
                    "rationale": "Prepare and review.",
                    "tasks": [{"title": "Draft", "due_date": due.isoformat()}],
                }
            ]
        },
        title="Second campaign",
        draft_token="second-campaign",
        start_date=start,
        milestone_detail="low",
    )
    second_task_id = ws.snapshot(second_id)["tasks"][0]["id"]
    ws.update_task(second_id, second_task_id, "done")
    requests = []

    class TaskStatusClient:
        last_metrics = {"done_reason": "stop"}

        def chat(self, **kwargs):
            requests.append(kwargs)
            marker = "Project and conversation context (JSON data):\n"
            scope = json.loads(kwargs["messages"][0]["content"].split(marker, 1)[1])
            matches = scope["exact_task_matches"]
            assert len(matches) == 1 and matches[0]["title"] == "Draft"
            answer = "Draft is " + matches[0]["status"] + "."
            return {"content": json.dumps({"answer": answer})}

    first_answer = ask_project_agent(
        str(first_id),
        "Is Draft done?",
        schedule_reader=ws.schedule_reader,
        client=TaskStatusClient(),
        history=ws.chat_history(first_id),
    )
    second_answer = ask_project_agent(
        str(second_id),
        "Is Draft done?",
        schedule_reader=ws.schedule_reader,
        client=TaskStatusClient(),
        history=ws.chat_history(second_id),
    )

    assert first_answer["answer"] == "Draft is not_started."
    assert second_answer["answer"] == "Draft is done."
    first_system = requests[0]["messages"][0]["content"]
    second_system = requests[1]["messages"][0]["content"]
    assert f'"selected_project_id":"{first_id}"' in first_system
    assert f'"selected_project_id":"{second_id}"' in second_system
    assert '"selected_project_name":"Campaign"' in first_system
    assert "Second campaign" not in first_system


def test_streamlit_limited_reply_is_visible_saved_and_can_be_continued(
    saved_workspace, monkeypatch
):
    ws, pid = saved_workspace
    calls = []

    def chat(self, **kwargs):
        calls.append(kwargs)
        self.last_metrics = {"done_reason": "length" if len(calls) == 1 else "stop"}
        content = (
            "**Next step**\nStart the draft."
            if len(calls) == 1
            else "Write the first sentence, then review it."
        )
        kwargs["on_progress"]({"text": content})
        return {"content": json.dumps({"answer": content})}

    monkeypatch.setattr(OllamaClient, "chat", chat)
    before = ws.snapshot(pid)
    app = run_app()
    send_chat(app, "what is my next step")
    assert not app.exception and not app.warning
    history = ws.chat_history(pid)
    assert history[-1]["content"] == "**Next step**\nStart the draft."
    assert history[-1]["activity"]["truncated"] is True
    assert any("Partial answer" in c.value for c in app.caption)
    button(app, "Continue reply").click().run()
    assert not app.exception and not app.warning
    history = ws.chat_history(pid)
    assert len(history) == 4 and history[-1]["activity"]["truncated"] is False
    assert history[-2]["content"].startswith("Please continue")
    assert any("Start the draft." in m["content"] for m in calls[1]["messages"])
    assert not any(b.label == "Continue reply" for b in app.button)
    assert ws.snapshot(pid) == before
