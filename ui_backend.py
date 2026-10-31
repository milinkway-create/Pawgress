"""Thin, persistent UI adapter over the team's planner, database, and progress.

The adapter owns the ``pawgress_ui_state`` metadata table. It holds UI preferences, draft
receipts, reward claims, conversation history, and the active focus timer; the
team's project/task/focus tables remain authoritative.
"""

from __future__ import annotations

import hashlib
import json
from contextlib import contextmanager
from copy import deepcopy
from datetime import date, datetime, timezone
from pathlib import Path
from threading import RLock
from typing import Any
from uuid import uuid4
from zoneinfo import ZoneInfo

from db import DEFAULT_DB_PATH, PawgressDB
from model_client import DEFAULT_HOST, DEFAULT_MODEL, normalize_host
from planner import milestone_preference, validate_plan
from progress import assess_progress
from public_reply import public_text
from validation import calendar_day, required_text, utc_timestamp

_UI_LOCK = RLock()
_DEFAULT_SETTINGS = {
    "pet_name": "Mochi",
    "companion_tone": "supportive",
    "focus_minutes": 25,
    "reduced_motion": False,
    "model": DEFAULT_MODEL,
    "timezone": "America/Los_Angeles",
    "ollama_host": DEFAULT_HOST,
    "room": "Inside",
}


def _utc(value: datetime | str | None = None) -> datetime:
    if value is None:
        return datetime.now(timezone.utc)
    return utc_timestamp(value, "Focus time")


class Workspace:
    """Open a fresh SQLite connection for each action, safe for Streamlit reruns."""

    def __init__(self, path: str | Path = DEFAULT_DB_PATH):
        if str(path) == ":memory:":
            raise ValueError("Workspace needs a file path so actions survive reruns.")
        self.path = Path(path)

    def _db(self) -> PawgressDB:
        db = PawgressDB(self.path)
        with db.connection:
            db.connection.execute(
                "CREATE TABLE IF NOT EXISTS pawgress_ui_state "
                "(key TEXT PRIMARY KEY, value TEXT NOT NULL)"
            )
        return db

    @contextmanager
    def _write(self):
        # SQLite serializes writes across processes; nested DB methods use
        # savepoints, so data and UI receipts either commit or roll back together.
        with _UI_LOCK, self._db() as db, db.transaction():
            yield db

    @staticmethod
    def _get(db: PawgressDB, key: str, default: Any = None) -> Any:
        row = db.connection.execute(
            "SELECT value FROM pawgress_ui_state WHERE key = ?", (key,)
        ).fetchone()
        return json.loads(row["value"]) if row else deepcopy(default)

    @staticmethod
    def _put(db: PawgressDB, key: str, value: Any) -> None:
        db.connection.execute(
            "INSERT INTO pawgress_ui_state (key, value) VALUES (?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            (key, json.dumps(value, ensure_ascii=False)),
        )

    @staticmethod
    def _project(db: PawgressDB, project_id: int) -> dict[str, Any]:
        project = db.get_project(project_id)
        if project is None:
            raise KeyError(f"Project {project_id} does not exist.")
        return project

    def list_projects(self) -> list[dict[str, Any]]:
        with self._db() as db:
            projects = db.list_projects()
            for project in projects:
                title = self._get(db, f"project:{project['id']}:title", "")
                project["display_name"] = title or project["goal"]
                project["plan_source"] = self._get(
                    db, f"project:{project['id']}:source", "imported"
                )
            return projects

    def snapshot(self, project_id: int) -> dict[str, Any]:
        with self._db() as db:
            snapshot = db.get_project_snapshot(project_id)
            title = self._get(db, f"project:{project_id}:title", "")
            snapshot["project"]["display_name"] = title or snapshot["project"]["goal"]
            snapshot["project"]["plan_source"] = self._get(
                db, f"project:{project_id}:source", "imported"
            )
            snapshot["project"]["milestone_detail"] = self._get(
                db, f"project:{project_id}:milestone_detail", "auto"
            )
            return snapshot

    def assessment(self, project_id: int, as_of: date | str | None = None) -> dict[str, Any]:
        snapshot = self.snapshot(project_id)
        return assess_progress(snapshot["project"], snapshot["tasks"], as_of=as_of).to_dict()

    def save_plan(
        self,
        goal: str,
        deadline: date | str,
        plan: dict[str, Any],
        title: str = "",
        draft_token: str = "",
        source: str = "ai",
        start_date: date | str | None = None,
        milestone_detail: str = "auto",
    ) -> int:
        milestone_preference(milestone_detail)
        deadline = calendar_day(deadline, "deadline").isoformat()
        start_text = (
            calendar_day(start_date, "Project start date").isoformat()
            if start_date is not None
            else None
        )
        clean = validate_plan(plan, deadline, start_date=start_text)
        if not isinstance(title, str) or not isinstance(draft_token, str):
            raise ValueError("Project title and draft token must be text.")
        if source not in {"ai", "example", "imported"}:
            raise ValueError("Plan source must be ai, example, or imported.")
        fingerprint = hashlib.sha256(
            json.dumps(
                {
                    "goal": goal,
                    "deadline": deadline,
                    "plan": clean,
                    "title": title.strip(),
                    "source": source,
                    **({"start_date": start_text} if start_text is not None else {}),
                    **(
                        {"milestone_detail": milestone_detail} if milestone_detail != "auto" else {}
                    ),
                },
                sort_keys=True,
                ensure_ascii=False,
            ).encode()
        ).hexdigest()
        key = f"draft:{draft_token}" if draft_token else None
        with self._write() as db:
            receipt = self._get(db, key) if key else None
            if receipt:
                if receipt["fingerprint"] != fingerprint:
                    raise ValueError(
                        "This draft has already been saved. Generate a new draft before saving changes."
                    )
                self._project(db, receipt["project_id"])
                return receipt["project_id"]
            project_id = db.create_project_with_plan(
                goal, deadline, clean["milestones"], start_date=start_text
            )
            if title.strip():
                self._put(db, f"project:{project_id}:title", title.strip())
            self._put(db, f"project:{project_id}:source", source)
            if milestone_detail != "auto":
                self._put(db, f"project:{project_id}:milestone_detail", milestone_detail)
            if key:
                self._put(db, key, {"project_id": project_id, "fingerprint": fingerprint})
            return project_id

    def update_project(self, project_id, *, title=None, **changes):
        """Save existing canonical records and display name in one transaction."""
        if title is not None:
            title = required_text(title, "Project name")
        with self._write() as db:
            project = db.update_project(project_id, **changes)
            if title is not None:
                self._put(db, f"project:{project_id}:title", title)
            return project

    def update_project_dates(self, project_id, deadline, *, milestone_dates=None, task_dates=None):
        with self._write() as db:
            return db.update_project_dates(
                project_id, deadline, milestone_dates=milestone_dates, task_dates=task_dates
            )

    def delete_project(self, project_id):
        """Remove canonical rows, project metadata, receipts and its active timer atomically."""
        with self._write() as db:
            db.delete_project(project_id)
            for row in db.connection.execute("SELECT key, value FROM pawgress_ui_state").fetchall():
                value = json.loads(row["value"])
                belongs = row["key"].startswith(f"project:{project_id}:") or (
                    row["key"].startswith(("draft:", "finished_focus:"))
                    and isinstance(value, dict)
                    and value.get("project_id") == project_id
                )
                if belongs:
                    db.connection.execute(
                        "DELETE FROM pawgress_ui_state WHERE key = ?", (row["key"],)
                    )
            active = self._get(db, "active_focus")
            if active and active["project_id"] == project_id:
                self._put(db, "active_focus", None)

    def update_task(self, project_id: int, task_id: int, status: str) -> dict[str, Any]:
        with self._write() as db:
            updated = db.update_task_status(project_id, task_id, status)
            self._claim_rewards(db, project_id)
            return updated

    def settings(self) -> dict[str, Any]:
        with self._db() as db:
            return {**_DEFAULT_SETTINGS, **self._get(db, "settings", {})}

    def save_settings(self, changes: dict[str, Any]) -> dict[str, Any]:
        if not isinstance(changes, dict):
            raise ValueError("Settings must be a dictionary.")
        if changes.keys() - _DEFAULT_SETTINGS.keys():
            raise ValueError("Unknown workspace setting.")
        if "companion_tone" in changes and changes["companion_tone"] not in {
            "supportive",
            "direct",
        }:
            raise ValueError("Response style must be supportive or direct.")
        if "room" in changes and changes["room"] not in {"Inside", "Outside"}:
            raise ValueError("Room must be Inside or Outside.")
        if "ollama_host" in changes:
            changes = {**changes, "ollama_host": normalize_host(changes["ollama_host"])}
        for key in ("pet_name", "companion_tone", "model", "timezone"):
            if key in changes and (not isinstance(changes[key], str) or not changes[key].strip()):
                raise ValueError(f"{key.replace('_', ' ').capitalize()} cannot be empty.")
        if "timezone" in changes:
            ZoneInfo(changes["timezone"])
        if "focus_minutes" in changes:
            value = changes["focus_minutes"]
            if isinstance(value, bool) or not isinstance(value, int) or not 1 <= value <= 180:
                raise ValueError("Focus length must be between 1 and 180 minutes.")
        if "reduced_motion" in changes and not isinstance(changes["reduced_motion"], bool):
            raise ValueError("Reduced motion must be true or false.")
        with self._write() as db:
            settings = {**_DEFAULT_SETTINGS, **self._get(db, "settings", {}), **changes}
            self._put(db, "settings", settings)
            return settings

    def chat_history(self, project_id: int) -> list[dict[str, Any]]:
        with self._db() as db:
            self._project(db, project_id)
            history = self._get(db, f"project:{project_id}:chat", [])
            visible = []
            for message in history:
                if message["role"] == "assistant":
                    clean = public_text(message["content"], allow_proposed=True)
                    if not clean:
                        continue
                    message = {**message, "content": clean}
                visible.append(message)
            return visible

    def append_chat(
        self,
        project_id: int,
        role: str,
        content: str,
        activity: Any = None,
    ) -> dict[str, Any]:
        if role not in {"user", "assistant"}:
            raise ValueError("Chat role must be user or assistant.")
        if not isinstance(content, str) or not content.strip():
            raise ValueError("Enter a message first.")
        if role == "assistant":
            content = public_text(content)
            if not content:
                raise ValueError("Only a final assistant answer can be saved.")
        message = {"role": role, "content": content.strip(), "created_at": _utc().isoformat()}
        if activity is not None:
            message["activity"] = activity
        with self._write() as db:
            self._project(db, project_id)
            key = f"project:{project_id}:chat"
            history = self._get(db, key, [])
            if (
                role == "user"
                and history
                and history[-1]["role"] == "user"
                and history[-1]["content"] == message["content"]
            ):
                return history[-1]
            history.append(message)
            self._put(db, key, history)
        return message

    def active_focus(self) -> dict[str, Any] | None:
        with self._db() as db:
            return self._get(db, "active_focus")

    def start_focus(
        self,
        project_id: int,
        task_id: int,
        now: datetime | str | None = None,
    ) -> dict[str, Any]:
        started = _utc(now).isoformat()
        with self._write() as db:
            active = self._get(db, "active_focus")
            if active:
                if active["project_id"] == project_id and active["task_id"] == task_id:
                    return active
                raise ValueError("End the active focus session before starting another task.")
            task = db.get_task(project_id, task_id)
            if task is None:
                raise KeyError("Select a task in the current project first.")
            if task["status"] == "done":
                raise ValueError("Choose an unfinished task for a focus session.")
            active = {
                "token": uuid4().hex,
                "project_id": project_id,
                "task_id": task_id,
                "started_at": started,
            }
            self._put(db, "active_focus", active)
            return active

    def finish_focus(self, token: str, now: datetime | str | None = None) -> dict[str, Any]:
        ended = _utc(now)
        if not isinstance(token, str) or not token:
            raise ValueError("Select the active focus session first.")
        with self._write() as db:
            receipt = self._get(db, f"finished_focus:{token}")
            if receipt:
                row = db.connection.execute(
                    "SELECT * FROM focus_sessions WHERE id = ? AND project_id = ?",
                    (receipt["session_id"], receipt["project_id"]),
                ).fetchone()
                if row:
                    return dict(row)
                raise ValueError("The saved focus record is no longer available.")
            active = self._get(db, "active_focus")
            if not active or active["token"] != token:
                raise ValueError("This focus session is no longer active.")
            # Recover if the real record committed before the UI receipt was saved.
            row = db.connection.execute(
                "SELECT * FROM focus_sessions WHERE project_id = ? AND task_id = ? "
                "AND started_at = ? ORDER BY id LIMIT 1",
                (active["project_id"], active["task_id"], active["started_at"]),
            ).fetchone()
            if row is None:
                session_id = db.record_focus_session(
                    active["project_id"],
                    active["task_id"],
                    active["started_at"],
                    ended,
                )
                row = db.connection.execute(
                    "SELECT * FROM focus_sessions WHERE id = ?", (session_id,)
                ).fetchone()
            session = dict(row)
            self._put(
                db,
                f"finished_focus:{token}",
                {
                    "session_id": session["id"],
                    "project_id": active["project_id"],
                },
            )
            current = self._get(db, "active_focus")
            if current and current["token"] == token:
                self._put(db, "active_focus", None)
            return session

    def _claim_rewards(self, db: PawgressDB, project_id: int) -> dict[str, Any]:
        snapshot = db.get_project_snapshot(project_id)
        key = f"project:{project_id}:companion"
        reward = self._get(db, key, {"earned_tasks": [], "earned_milestones": [], "treats": 0})
        done = {task["id"] for task in snapshot["tasks"] if task["status"] == "done"}
        claimed = set(reward["earned_tasks"])
        reward["treats"] += len(done - claimed)
        reward["earned_tasks"] = sorted(claimed | done)
        milestones = set(reward["earned_milestones"])
        for milestone in snapshot["milestones"]:
            tasks = [task for task in snapshot["tasks"] if task["milestone_id"] == milestone["id"]]
            if tasks and all(task["id"] in done for task in tasks):
                milestones.add(milestone["id"])
        reward["earned_milestones"] = sorted(milestones)
        reward.update(
            {
                "ball": len(reward["earned_tasks"]) >= 2,
                "bed": bool(milestones),
                "stage": min(3, len(milestones)),
            }
        )
        self._put(db, key, reward)
        return reward

    def companion(self, project_id: int) -> dict[str, Any]:
        with self._write() as db:
            return self._claim_rewards(db, project_id)

    def feed_pet(self, project_id: int) -> dict[str, Any]:
        with self._write() as db:
            reward = self._claim_rewards(db, project_id)
            if reward["treats"] < 1:
                raise ValueError("Complete a task to earn a treat for your companion.")
            reward["treats"] -= 1
            self._put(db, f"project:{project_id}:companion", reward)
            return reward

    def schedule_reader(
        self, project_id: str, as_of: date | str | None = None
    ) -> dict[str, Any] | None:
        try:
            selected_id = int(project_id)
        except (TypeError, ValueError):
            return None
        try:
            snapshot = self.snapshot(selected_id)
        except KeyError:
            return None
        assessment = assess_progress(snapshot["project"], snapshot["tasks"], as_of=as_of).to_dict()
        if assessment["status"] == "insufficient_data":
            raise ValueError("Save a plan with tasks before asking about its progress.")
        return {
            "project_id": str(project_id),
            "project_name": snapshot["project"]["display_name"],
            "project_goal": snapshot["project"]["goal"],
            "as_of": assessment["as_of"],
            "deadline": snapshot["project"]["deadline"],
            "status": assessment["status"],
            "reason": assessment["reason"],
            "data_source": "team_database",
            "tasks": [
                {
                    "task_id": str(task["id"]),
                    "title": task["title"],
                    "due_date": task["due_date"],
                    "status": task["status"],
                }
                for task in snapshot["tasks"]
            ],
        }
