"""Lifecycle checks against the real team SQLite/planner/progress modules."""

import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory

from pawgress.agent import check_schedule
from pawgress.db import PawgressDB
from pawgress.ui_backend import Workspace


class WorkspaceTests(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / "workspace.sqlite3"
        self.workspace = Workspace(self.path)
        self.today = date.today()
        self.deadline = (self.today + timedelta(days=20)).isoformat()
        self.plan = {
            "milestones": [
                {
                    "title": "Prepare launch",
                    "due_date": self.deadline,
                    "tasks": [
                        {"title": "Create the design", "due_date": self.deadline},
                        {"title": "Publish the website", "due_date": self.deadline},
                    ],
                }
            ]
        }
        self.project_id = self.workspace.save_plan(
            "Launch a useful website",
            self.deadline,
            self.plan,
            title="Website launch",
            draft_token="first-draft",
            source="example",
        )
        self.tasks = self.workspace.snapshot(self.project_id)["tasks"]
        self.start = datetime.now(timezone.utc)

    def test_saved_data_source_and_draft_receipt_survive_restart(self):
        restarted = Workspace(self.path)
        saved_id = restarted.save_plan(
            "Launch a useful website",
            self.deadline,
            self.plan,
            title="Website launch",
            draft_token="first-draft",
            source="example",
        )
        self.assertEqual(saved_id, self.project_id)
        self.assertEqual(len(restarted.list_projects()), 1)
        project = restarted.snapshot(saved_id)["project"]
        self.assertEqual(project["display_name"], "Website launch")
        self.assertEqual(project["plan_source"], "example")
        self.assertEqual(len(restarted.snapshot(saved_id)["tasks"]), 2)
        with self.assertRaisesRegex(ValueError, "already been saved"):
            restarted.save_plan(
                "A changed goal", self.deadline, self.plan, draft_token="first-draft"
            )

    def test_legacy_project_is_not_labelled_ai_generated(self):
        with PawgressDB(self.path) as db:
            project_id = db.create_project_with_plan(
                "Imported project", self.deadline, self.plan["milestones"]
            )
        self.assertEqual(self.workspace.snapshot(project_id)["project"]["plan_source"], "imported")

    def test_invalid_or_past_plan_never_creates_project(self):
        past = (self.today - timedelta(days=1)).isoformat()
        invalid = {
            "milestones": [
                {
                    "title": "Already overdue",
                    "due_date": past,
                    "tasks": [{"title": "Do work", "due_date": past}],
                }
            ]
        }
        with self.assertRaisesRegex(ValueError, "past due"):
            self.workspace.save_plan("Bad plan", self.deadline, invalid, draft_token="bad")
        self.assertEqual(len(self.workspace.list_projects()), 1)
        invalid["milestones"][0]["due_date"] = self.deadline
        invalid["milestones"][0]["tasks"][0]["due_date"] = (
            self.today + timedelta(days=21)
        ).isoformat()
        with self.assertRaisesRegex(ValueError, "after its milestone"):
            self.workspace.save_plan("Bad plan", self.deadline, invalid)
        self.assertEqual(len(self.workspace.list_projects()), 1)

    def test_actual_task_status_drives_assessment_and_agent_snapshot(self):
        task_id = self.tasks[0]["id"]
        self.workspace.update_task(self.project_id, task_id, "blocked")
        risk = self.workspace.assessment(self.project_id, as_of=self.today)
        self.assertEqual(risk["status"], "at_risk")
        self.assertIn("blocked", risk["reason"])
        snapshot = check_schedule(
            str(self.project_id),
            lambda project_id: self.workspace.schedule_reader(project_id, as_of=self.today),
        )
        self.assertTrue(snapshot["ok"])
        self.assertEqual(snapshot["schedule"]["data_source"], "team_database")
        self.assertEqual(snapshot["schedule"]["tasks"][0]["status"], "blocked")
        self.assertIn("blocked", snapshot["schedule"]["reason"])
        self.workspace.update_task(self.project_id, task_id, "done")
        self.assertEqual(self.workspace.assessment(self.project_id)["completed_tasks"], 1)
        self.assertEqual(
            self.workspace.schedule_reader(str(self.project_id))["tasks"][0]["status"], "done"
        )
        self.assertIsNone(self.workspace.schedule_reader("missing"))
        self.assertIsNone(self.workspace.schedule_reader("9999"))

    def test_completed_claims_are_persistent_and_not_earned_again_after_reopen(self):
        first, second = [task["id"] for task in self.tasks]
        self.workspace.update_task(self.project_id, first, "done")
        reward = self.workspace.companion(self.project_id)
        self.assertEqual(reward["treats"], 1)
        self.assertFalse(reward["ball"])
        self.assertEqual(self.workspace.feed_pet(self.project_id)["treats"], 0)
        self.workspace.update_task(self.project_id, first, "not_started")
        self.workspace.update_task(self.project_id, first, "done")
        self.assertEqual(self.workspace.companion(self.project_id)["treats"], 0)
        self.workspace.update_task(self.project_id, second, "done")
        reward = Workspace(self.path).companion(self.project_id)
        self.assertEqual(reward["treats"], 1)
        self.assertTrue(reward["ball"])
        self.assertTrue(reward["bed"])
        self.assertEqual(reward["stage"], 1)
        self.workspace.update_task(self.project_id, second, "not_started")
        self.assertEqual(self.workspace.companion(self.project_id)["stage"], 1)
        self.workspace.feed_pet(self.project_id)
        with self.assertRaisesRegex(ValueError, "earn a treat"):
            self.workspace.feed_pet(self.project_id)

    def test_pet_growth_tracks_task_progress_and_keeps_earned_stages(self):
        first, second = [task["id"] for task in self.tasks]
        self.assertEqual(self.workspace.companion(self.project_id)["growth_stage"], 0)

        self.workspace.update_task(self.project_id, first, "done")
        growth = self.workspace.companion(self.project_id)
        self.assertEqual(growth["growth_stage"], 1)
        self.assertEqual(growth["growth_percent"], 50)

        self.workspace.update_task(self.project_id, first, "not_started")
        growth = self.workspace.companion(self.project_id)
        self.assertEqual(growth["growth_stage"], 1)
        self.assertEqual(growth["growth_percent"], 0)

        self.workspace.update_task(self.project_id, first, "done")
        self.workspace.update_task(self.project_id, second, "done")
        growth = Workspace(self.path).companion(self.project_id)
        self.assertEqual(growth["growth_stage"], 2)
        self.assertEqual(growth["growth_percent"], 100)

        self.workspace.update_task(self.project_id, second, "not_started")
        reopened = Workspace(self.path).companion(self.project_id)
        self.assertEqual(reopened["growth_stage"], 2)
        self.assertEqual(reopened["growth_percent"], 50)

    def test_completion_celebration_is_claimed_once_and_survives_restart(self):
        first, second = [task["id"] for task in self.tasks]
        self.assertFalse(self.workspace.claim_completion_celebration(self.project_id))
        self.workspace.update_tasks(self.project_id, [first, second], "done")
        self.assertTrue(self.workspace.claim_completion_celebration(self.project_id))
        self.assertFalse(Workspace(self.path).claim_completion_celebration(self.project_id))
        self.assertEqual(self.workspace.completion_summary(self.project_id)["completed_tasks"], 2)

    def test_skipped_work_does_not_block_required_milestone_pet_reward(self):
        first, second = [task["id"] for task in self.tasks]
        self.workspace.set_task_skipped(self.project_id, first, True)
        self.workspace.update_task(self.project_id, second, "done")
        reward = self.workspace.companion(self.project_id)
        self.assertTrue(reward["bed"])
        self.assertEqual(
            reward["earned_milestones"],
            [self.workspace.snapshot(self.project_id)["milestones"][0]["id"]],
        )

    def test_focus_survives_restart_and_end_never_completes_task_or_earns_reward(self):
        active = self.workspace.start_focus(self.project_id, self.tasks[0]["id"], now=self.start)
        restarted = Workspace(self.path)
        self.assertEqual(restarted.active_focus(), active)
        self.assertEqual(restarted.start_focus(self.project_id, self.tasks[0]["id"]), active)
        session = restarted.finish_focus(active["token"], now=self.start + timedelta(seconds=65))
        self.assertEqual(session["duration_seconds"], 65)
        self.assertIsNone(restarted.active_focus())
        saved = restarted.snapshot(self.project_id)
        self.assertEqual(len(saved["focus_sessions"]), 1)
        self.assertEqual(saved["tasks"][0]["status"], "not_started")
        self.assertEqual(restarted.companion(self.project_id)["treats"], 0)
        self.assertEqual(restarted.assessment(self.project_id)["completed_tasks"], 0)
        duplicate = Workspace(self.path).finish_focus(active["token"])
        self.assertEqual(duplicate["id"], session["id"])
        self.assertEqual(len(restarted.snapshot(self.project_id)["focus_sessions"]), 1)

    def test_invalid_focus_end_preserves_active_session(self):
        with self.assertRaisesRegex(ValueError, "time zone"):
            self.workspace.start_focus(
                self.project_id, self.tasks[0]["id"], now=datetime(2026, 1, 1)
            )
        active = self.workspace.start_focus(self.project_id, self.tasks[0]["id"], now=self.start)
        with self.assertRaisesRegex(ValueError, "at least one second"):
            self.workspace.finish_focus(
                active["token"], now=self.start + timedelta(milliseconds=999)
            )
        self.assertEqual(self.workspace.active_focus(), active)
        with self.assertRaisesRegex(ValueError, "active focus"):
            self.workspace.start_focus(self.project_id, self.tasks[1]["id"])
        with self.assertRaisesRegex(ValueError, "no longer active"):
            self.workspace.finish_focus("wrong-token")
        self.assertEqual(self.workspace.active_focus(), active)

    def test_focus_recovers_real_record_committed_before_ui_receipt(self):
        active = self.workspace.start_focus(self.project_id, self.tasks[0]["id"], now=self.start)
        with PawgressDB(self.path) as db:
            saved_id = db.record_focus_session(
                self.project_id,
                self.tasks[0]["id"],
                active["started_at"],
                self.start + timedelta(seconds=8),
            )
        finished = Workspace(self.path).finish_focus(
            active["token"], now=self.start + timedelta(seconds=30)
        )
        self.assertEqual(finished["id"], saved_id)
        self.assertEqual(finished["duration_seconds"], 8)
        self.assertEqual(len(self.workspace.snapshot(self.project_id)["focus_sessions"]), 1)
        self.assertIsNone(self.workspace.active_focus())

    def test_concurrent_end_records_one_session(self):
        active = self.workspace.start_focus(self.project_id, self.tasks[0]["id"], now=self.start)

        def finish(_):
            return Workspace(self.path).finish_focus(
                active["token"], now=self.start + timedelta(seconds=10)
            )["id"]

        with ThreadPoolExecutor(max_workers=4) as pool:
            result = list(pool.map(finish, range(4)))
        self.assertEqual(len(set(result)), 1)
        self.assertEqual(len(self.workspace.snapshot(self.project_id)["focus_sessions"]), 1)

    def test_settings_and_project_chat_survive_restart(self):
        self.workspace.save_settings(
            {"pet_name": "Pixel", "focus_minutes": 45, "reduced_motion": True}
        )
        self.workspace.append_chat(self.project_id, "user", "How am I doing?")
        self.workspace.append_chat(
            self.project_id,
            "assistant",
            "Your next task is the design.",
            activity=[{"event": "tool_result"}],
        )
        restarted = Workspace(self.path)
        self.assertEqual(restarted.settings()["pet_name"], "Pixel")
        self.assertEqual(restarted.settings()["focus_minutes"], 45)
        self.assertEqual(len(restarted.chat_history(self.project_id)), 2)
        self.assertEqual(
            restarted.chat_history(self.project_id)[1]["activity"], [{"event": "tool_result"}]
        )
        with self.assertRaises(ValueError):
            restarted.save_settings({"focus_minutes": -1})
        with self.assertRaises(ValueError):
            restarted.append_chat(self.project_id, "user", " ")


if __name__ == "__main__":
    unittest.main()
