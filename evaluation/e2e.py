"""Real generated plan → temporary SQLite → blocked task → read-only agent."""

from pathlib import Path
from tempfile import TemporaryDirectory

from pawgress.agent import ask_project_agent
from pawgress.ui_backend import Workspace


def verify_plan(plan, *, deadline, as_of, client, model):
    """Reuse the current run's accepted plan and client; never touch user data."""
    with TemporaryDirectory() as folder:
        ws = Workspace(Path(folder) / "e2e.sqlite3")
        pid = ws.save_plan(
            "Live evaluated project",
            deadline,
            plan,
            draft_token="e2e",
            source="ai",
            start_date=as_of,
        )
        tid = ws.snapshot(pid)["tasks"][0]["id"]
        ws.update_task(pid, tid, "blocked")
        before = ws.snapshot(pid)
        expected = ws.assessment(pid, as_of=as_of)["status"]
        result = ask_project_agent(
            str(pid),
            "Which task is blocked? Explain my current status and suggest one next action.",
            schedule_reader=lambda value: ws.schedule_reader(value, as_of=as_of),
            client=client,
            model=model,
            fast_context=False,
        )
        schedule = result.get("schedule") or {}
        checks = {
            "plan_saved_and_read_back": before["project"]["plan_source"] == "ai"
            and bool(before["tasks"]),
            "tool_used_real_database": schedule.get("data_source") == "team_database",
            "status_matches_saved_facts": schedule.get("status") == expected,
            "blocked_task_preserved": any(
                t["task_id"] == str(tid) and t["status"] == "blocked"
                for t in schedule.get("tasks", [])
            ),
            "project_unchanged_after_chat": before == ws.snapshot(pid),
            "model_timing_preserved": all(
                actual.get(key) == expected.get(key)
                for actual, expected in zip(before["milestones"], plan["milestones"])
                for key in ("start_date", "due_date", "rationale")
            ),
        }
        return {
            "checks": checks,
            "all_passed": all(checks.values()),
            "result": result,
            "limits": "Synthetic goal in real SQLite; human answer-quality review still required.",
        }
