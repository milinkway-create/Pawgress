"""Failure-injection tests cover durable actions, not just happy-path outputs."""

from datetime import date, datetime, timedelta, timezone
from unittest.mock import patch

import pytest

from pawgress.db import PawgressDB
from pawgress.ui_backend import Workspace


@pytest.fixture
def saved(tmp_path):
    ws = Workspace(tmp_path / "test.sqlite3")
    due = (date.today() + timedelta(days=20)).isoformat()
    plan = {
        "milestones": [
            {
                "title": "Launch",
                "due_date": due,
                "tasks": [{"title": "Build demo", "due_date": due}],
            }
        ]
    }
    pid = ws.save_plan("Build a demo", due, plan)
    return ws, pid, ws.snapshot(pid)["tasks"][0]["id"], due, plan


def test_save_failure_rolls_back_project_and_receipt(saved):
    ws, _, _, due, plan = saved
    original = ws._put

    def fail_receipt(db, key, value):
        original(db, key, value)
        if key.startswith("draft:"):
            raise RuntimeError("injected receipt failure")

    with patch.object(ws, "_put", side_effect=fail_receipt), pytest.raises(RuntimeError):
        ws.save_plan("New goal", due, plan, draft_token="retry")
    assert len(ws.list_projects()) == 1
    ws.save_plan("New goal", due, plan, draft_token="retry")
    assert len(ws.list_projects()) == 2


def test_reward_failure_rolls_back_task_completion(saved):
    ws, pid, tid, _, _ = saved
    with (
        patch.object(ws, "_claim_rewards", side_effect=RuntimeError("injected")),
        pytest.raises(RuntimeError),
    ):
        ws.update_task(pid, tid, "done")
    assert ws.snapshot(pid)["tasks"][0]["status"] == "not_started"
    assert ws.companion(pid)["treats"] == 0


def test_focus_receipt_failure_rolls_back_record_and_can_retry(saved):
    ws, pid, tid, _, _ = saved
    now = datetime.now(timezone.utc)
    active = ws.start_focus(pid, tid, now=now)
    original = ws._put

    def fail_receipt(db, key, value):
        original(db, key, value)
        if key.startswith("finished_focus:"):
            raise RuntimeError("injected")

    with patch.object(ws, "_put", side_effect=fail_receipt), pytest.raises(RuntimeError):
        ws.finish_focus(active["token"], now=now + timedelta(seconds=10))
    assert ws.snapshot(pid)["focus_sessions"] == []
    assert ws.active_focus() == active
    ws.finish_focus(active["token"], now=now + timedelta(seconds=10))
    ws.finish_focus(active["token"])
    assert len(ws.snapshot(pid)["focus_sessions"]) == 1


def test_outer_transaction_controls_nested_db_method(saved):
    ws, pid, tid, _, _ = saved
    with PawgressDB(ws.path) as db:
        with pytest.raises(RuntimeError), db.transaction():
            db.update_task_status(pid, tid, "done")
            raise RuntimeError("outer failure")
        assert db.get_task(pid, tid)["status"] == "not_started"


@pytest.mark.parametrize(
    "changes",
    [
        {"companion_tone": "unknown"},
        {"room": "invalid"},
        {"unknown": True},
        {"ollama_host": "http://"},
        {"timezone": "not/a-zone"},
    ],
)
def test_settings_cannot_save_values_that_break_ui(saved, changes):
    from zoneinfo import ZoneInfoNotFoundError

    ws = saved[0]
    before = ws.settings()
    with pytest.raises((ValueError, ZoneInfoNotFoundError)):
        ws.save_settings(changes)
    assert ws.settings() == before
