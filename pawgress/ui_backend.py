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
from secrets import choice
from threading import RLock
from typing import Any
from uuid import uuid4
from zoneinfo import ZoneInfo

from .db import DEFAULT_DB_PATH, PawgressDB
from .model_client import DEFAULT_HOST, DEFAULT_MODEL, normalize_host
from .planner import milestone_preference, validate_plan
from .progress import assess_progress
from .public_reply import public_text
from .validation import calendar_day, required_text, utc_timestamp

_UI_LOCK = RLock()
SAFE_PET_NAMES = ("Mochi", "Coco", "Maple", "Pip", "Sunny", "Peanut", "Olive", "Biscuit")
PET_SHOP = {"toy": 2, "house": 3, "decoration": 2}
PET_GROWTH_STAGES = ("Baby", "Youth", "Grown")

PET_MAX_LEVELS = {"toy": 3, "house": 3, "decoration": 1}


def pet_upgrade_cost(item: str, current_level: int) -> int | None:
    """Return the next purchase cost; toy and house upgrades get pricier by level."""
    if item not in PET_SHOP:
        raise ValueError("Unknown item.")
    if current_level >= PET_MAX_LEVELS[item]:
        return None
    return PET_SHOP[item] + (current_level if item in {"toy", "house"} else 0)


def random_pet_name():
    return choice(SAFE_PET_NAMES)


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
            settings = {**_DEFAULT_SETTINGS, **self._get(db, "settings", {})}
            for row in db.connection.execute("SELECT id FROM projects"):
                key = f"project:{row['id']}:pet"
                if self._get(db, key) is None:
                    self._put(
                        db,
                        key,
                        {"type": "dog", "name": settings["pet_name"], "room": settings["room"]},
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
                project["archived"] = bool(
                    self._get(db, f"project:{project['id']}:archived", False)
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
            snapshot["project"]["archived"] = bool(
                self._get(db, f"project:{project_id}:archived", False)
            )
            snapshot["pet"] = self._pet(db, project_id)
            snapshot["task_updates"] = self._get(db, f"project:{project_id}:task_updates", {})
            snapshot["priorities"] = self._get(db, f"project:{project_id}:priorities", {})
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
        pet_type: str = "dog",
        pet_name: str | None = None,
    ) -> int:
        milestone_preference(milestone_detail)
        if pet_type not in {"dog", "cat"}:
            raise ValueError("Choose a dog or cat companion.")
        pet_name = required_text(pet_name or self.settings()["pet_name"], "Pet name")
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
                    "pet_type": pet_type,
                    "pet_name": pet_name,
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
            self._put(
                db,
                f"project:{project_id}:pet",
                {"type": pet_type, "name": pet_name, "room": "Inside"},
            )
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
            self._ensure_open(db, project_id)
            before = {t["id"]: t for t in db.list_tasks(project_id)}
            project = db.update_project(project_id, **changes)
            changed = [t["id"] for t in db.list_tasks(project_id) if t != before[t["id"]]]
            if changed:
                self._touch_tasks(db, project_id, changed)
            if title is not None:
                self._put(db, f"project:{project_id}:title", title)
            return project

    def update_project_dates(self, project_id, deadline, *, milestone_dates=None, task_dates=None):
        with self._write() as db:
            self._ensure_open(db, project_id)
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
            self._ensure_open(db, project_id)
            updated = db.update_task_status(project_id, task_id, status)
            self._touch_tasks(db, project_id, [task_id])
            self._claim_rewards(db, project_id)
            self._sync_completion(db, project_id)
            return updated

    def set_task_skipped(self, project_id: int, task_id: int, skipped: bool) -> dict[str, Any]:
        with self._write() as db:
            self._ensure_open(db, project_id)
            current = db.get_task(project_id, task_id)
            if current is None:
                raise KeyError(f"task {task_id} is not in project {project_id}")
            if skipped and current["status"] == "done":
                raise ValueError("Reopen a completed task before marking it unnecessary.")
            updated = db.set_task_skipped(project_id, task_id, skipped)
            self._touch_tasks(db, project_id, [task_id])
            self._sync_completion(db, project_id)
            return updated

    def set_tasks_skipped(self, project_id: int, task_ids, skipped: bool = True):
        ids = set(task_ids)
        if not ids:
            raise ValueError("Select at least one task.")
        with self._write() as db:
            self._ensure_open(db, project_id)
            tasks = {task["id"]: task for task in db.list_tasks(project_id)}
            if not ids <= tasks.keys():
                raise KeyError(f"Selected task(s) are not in project {project_id}.")
            if skipped and any(tasks[task_id]["status"] == "done" for task_id in ids):
                raise ValueError("Reopen completed tasks before marking them unnecessary.")
            for task_id in ids:
                db.set_task_skipped(project_id, task_id, skipped)
            self._touch_tasks(db, project_id, ids)
            self._sync_completion(db, project_id)

    def delete_tasks(self, project_id: int, task_ids):
        ids = set(task_ids)
        if not ids:
            raise ValueError("Select at least one task.")
        with self._write() as db:
            self._ensure_open(db, project_id)
            tasks = {task["id"]: task for task in db.list_tasks(project_id)}
            if not ids <= tasks.keys():
                raise KeyError(f"Selected task(s) are not in project {project_id}.")
            active = self._get(db, "active_focus")
            if active and active["project_id"] == project_id and active["task_id"] in ids:
                raise ValueError("End the affected focus session before deleting.")
            db.delete_tasks(project_id, ids)
            self._claim_rewards(db, project_id)
            self._sync_completion(db, project_id)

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
            self._ensure_open(db, project_id)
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
                "running_since": started,
                "elapsed_seconds": 0,
                "paused": False,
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
                if self.focus_elapsed(active, ended) < 1:
                    raise ValueError("Record at least one second of active focus before saving.")
                session_id = db.record_focus_session(
                    active["project_id"],
                    active["task_id"],
                    active["started_at"],
                    ended,
                )
                db.connection.execute(
                    "UPDATE focus_sessions SET duration_seconds = ? WHERE id = ?",
                    (int(self.focus_elapsed(active, ended)), session_id),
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
            required = [task for task in tasks if not task.get("skipped")]
            if required and all(task["id"] in done for task in required):
                milestones.add(milestone["id"])
        reward["earned_milestones"] = sorted(milestones)
        required_tasks = [
            task
            for task in snapshot["tasks"]
            if not task.get("skipped") and not task.get("deleted")
        ]
        completed_tasks = sum(task["status"] == "done" for task in required_tasks)
        total_tasks = len(required_tasks)
        current_level = (
            2
            if total_tasks and completed_tasks == total_tasks
            else 1
            if total_tasks and completed_tasks * 3 >= total_tasks
            else 0
        )
        reward.update(
            {
                "ball": len(reward["earned_tasks"]) >= 2,
                "bed": bool(milestones),
                "stage": min(3, len(milestones)),
                "growth_stage": max(int(reward.get("growth_stage", 0)), current_level),
                "growth_percent": round(100 * completed_tasks / total_tasks) if total_tasks else 0,
            }
        )
        self._put(db, key, reward)
        return reward

    def companion(self, project_id: int) -> dict[str, Any]:
        with self._write() as db:
            if self._get(db, f"project:{project_id}:archived", False):
                return self._get(
                    db,
                    f"project:{project_id}:companion",
                    {
                        "earned_tasks": [],
                        "earned_milestones": [],
                        "treats": 0,
                        "stage": 0,
                        "bed": False,
                        "ball": False,
                    },
                )
            return self._claim_rewards(db, project_id)

    def feed_pet(self, project_id: int) -> dict[str, Any]:
        with self._write() as db:
            self._ensure_open(db, project_id)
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
            "milestones": snapshot["milestones"],
            "focus_sessions": snapshot["focus_sessions"],
            "recorded_focus_seconds": sum(
                s["duration_seconds"] for s in snapshot["focus_sessions"]
            ),
            "pet": snapshot["pet"],
            "archived": snapshot["project"]["archived"],
            "tasks": [
                {
                    "task_id": str(task["id"]),
                    "milestone_id": str(task["milestone_id"]),
                    "title": task["title"],
                    "due_date": task["due_date"],
                    "status": task["status"],
                    "skipped": bool(task.get("skipped")),
                    "depends_on": [str(task_id) for task_id in task.get("depends_on", [])],
                }
                for task in snapshot["tasks"]
            ],
        }

    @staticmethod
    def _ensure_open(db, project_id):
        Workspace._project(db, project_id)
        if Workspace._get(db, f"project:{project_id}:archived", False):
            raise ValueError("Archived projects are read-only.")

    @staticmethod
    def _pet(db, project_id):
        settings = {**_DEFAULT_SETTINGS, **Workspace._get(db, "settings", {})}
        return Workspace._get(
            db,
            f"project:{project_id}:pet",
            {
                "type": "dog",
                "name": settings["pet_name"],
                "room": settings["room"],
            },
        )

    def set_pet(self, project_id, *, name=None, room=None):
        with self._write() as db:
            self._ensure_open(db, project_id)
            pet = self._pet(db, project_id)
            if name is not None:
                pet["name"] = required_text(name, "Pet name")[:24]
            if room is not None:
                if room not in {"Inside", "Outside"}:
                    raise ValueError("Choose Inside or Outside.")
                pet["room"] = room
            self._put(db, f"project:{project_id}:pet", pet)
            return pet

    @staticmethod
    def focus_elapsed(active, now=None):
        if not active:
            return 0
        saved = active.get("elapsed_seconds", 0)
        if active.get("paused"):
            return saved
        since = _utc(active.get("running_since", active["started_at"]))
        return saved + max(0, (_utc(now) - since).total_seconds())

    def pause_focus(self, token, *, resume=False, now=None):
        moment = _utc(now)
        with self._write() as db:
            active = self._get(db, "active_focus")
            if not active or active["token"] != token:
                raise ValueError("This focus session is no longer active.")
            self._ensure_open(db, active["project_id"])
            if resume and active.get("paused"):
                active.update(paused=False, running_since=moment.isoformat())
            elif not resume and not active.get("paused"):
                active.update(elapsed_seconds=self.focus_elapsed(active, moment), paused=True)
            self._put(db, "active_focus", active)
            return active

    @staticmethod
    def _touch_tasks(db, project_id, task_ids):
        key = f"project:{project_id}:task_updates"
        updates = Workspace._get(db, key, {})
        for task_id in task_ids:
            updates[str(task_id)] = _utc().isoformat()
        Workspace._put(db, key, updates)

    @staticmethod
    def _sync_completion(db, project_id):
        snapshot = db.get_project_snapshot(project_id)
        tasks = [t for t in snapshot["tasks"] if not t.get("skipped")]
        complete = bool(tasks) and all(t["status"] == "done" for t in tasks)
        key = f"project:{project_id}:completed_at"
        if complete and not Workspace._get(db, key):
            dates = [t["completed_at"] for t in tasks if t.get("completed_at")]
            Workspace._put(db, key, max(dates) if dates else _utc().isoformat())
        elif not complete:
            Workspace._put(db, key, None)
        return complete

    def completion_summary(self, project_id):
        with self._db() as db:
            snapshot = db.get_project_snapshot(project_id)
            tasks = snapshot["tasks"]
            required_tasks = [t for t in tasks if not t.get("skipped")]
            complete = bool(required_tasks) and all(t["status"] == "done" for t in required_tasks)
            completed_at = self._get(db, f"project:{project_id}:completed_at")
            if complete and not completed_at:
                dates = [t["completed_at"] for t in tasks if t.get("completed_at")]
                completed_at = max(dates) if dates else None
            return {
                "complete": complete,
                "completed_at": completed_at,
                "tasks": len(tasks),
                "completed_tasks": sum(t["status"] == "done" for t in required_tasks),
                "required_tasks": len(required_tasks),
                "skipped_tasks": len(tasks) - len(required_tasks),
                "milestones": sum(
                    bool(
                        owned := [
                            t
                            for t in tasks
                            if t["milestone_id"] == m["id"] and not t.get("skipped")
                        ]
                    )
                    and all(t["status"] == "done" for t in owned)
                    for m in snapshot["milestones"]
                ),
                "required_milestones": sum(
                    any(t["milestone_id"] == m["id"] and not t.get("skipped") for t in tasks)
                    for m in snapshot["milestones"]
                ),
                "focus_seconds": sum(s["duration_seconds"] for s in snapshot["focus_sessions"]),
                "start_date": snapshot["project"].get("start_date")
                or snapshot["project"]["created_at"][:10],
            }

    def claim_completion_celebration(self, project_id):
        """Return True once when required work first reaches completion."""
        with self._write() as db:
            snapshot = db.get_project_snapshot(project_id)
            required = [task for task in snapshot["tasks"] if not task.get("skipped")]
            if not required or any(task["status"] != "done" for task in required):
                return False
            key = f"project:{project_id}:celebration_shown"
            if self._get(db, key, False):
                return False
            self._put(db, key, True)
            return True

    def archive_project(self, project_id):
        with self._write() as db:
            self._ensure_open(db, project_id)
            if not self._sync_completion(db, project_id):
                raise ValueError("Complete all tasks before archiving.")
            active = self._get(db, "active_focus")
            if active and active["project_id"] == project_id:
                raise ValueError("End the active focus session before archiving.")
            self._put(db, f"project:{project_id}:archived", True)

    def update_tasks(self, project_id, task_ids, status):
        ids = set(task_ids)
        if not ids:
            raise ValueError("Select at least one task.")
        with self._write() as db:
            self._ensure_open(db, project_id)
            tasks = {task["id"]: task for task in db.list_tasks(project_id)}
            if not ids <= tasks.keys():
                raise KeyError(f"Selected task(s) are not in project {project_id}.")
            if status == "done":
                selected = ids.copy()
                while selected:
                    ready = {
                        task_id
                        for task_id in selected
                        if not tasks[task_id].get("skipped")
                        if all(
                            dependency not in tasks
                            or tasks[dependency]["status"] == "done"
                            or tasks[dependency].get("skipped")
                            or (dependency in ids and dependency not in selected)
                            for dependency in tasks[task_id].get("depends_on", [])
                        )
                    }
                    skipped_selected = {
                        task_id for task_id in selected if tasks[task_id].get("skipped")
                    }
                    if skipped_selected:
                        raise ValueError("Mark selected tasks as required before completing them.")
                    if not ready:
                        blocked_titles = [tasks[task_id]["title"] for task_id in sorted(selected)]
                        raise ValueError(
                            "Complete or skip prerequisites before these tasks: "
                            + ", ".join(blocked_titles)
                        )
                    for task_id in ready:
                        db.update_task_status(project_id, task_id, status)
                        tasks[task_id]["status"] = "done"
                    selected -= ready
            else:
                for task_id in ids:
                    db.update_task_status(project_id, task_id, status)
            self._touch_tasks(db, project_id, ids)
            self._claim_rewards(db, project_id)
            self._sync_completion(db, project_id)

    def complete_milestone(self, project_id, milestone_id):
        with self._write() as db:
            self._ensure_open(db, project_id)
            tasks = [t for t in db.list_tasks(project_id) if t["milestone_id"] == milestone_id]
            if not tasks:
                raise ValueError("The milestone has no tasks.")
            required = [task for task in tasks if not task.get("skipped")]
            if not required:
                raise ValueError("The milestone has no required tasks to complete.")
            if any(t["status"] != "done" and not t.get("skipped") for t in tasks):
                raise ValueError("Complete each required task before completing the milestone.")

    def buy_pet_item(self, project_id, item):
        if item not in PET_SHOP:
            raise ValueError("Unknown item.")
        with self._write() as db:
            self._ensure_open(db, project_id)
            reward = self._claim_rewards(db, project_id)
            key = f"project:{project_id}:upgrades"
            upgrades = self._get(db, key, {})
            current_level = upgrades.get(item, 0)
            if item == "house" and current_level == 0 and not reward["bed"]:
                raise ValueError("Complete a milestone to unlock the cozy bed before redeeming it.")
            if item == "toy" and current_level == 0 and not reward["ball"]:
                raise ValueError("Complete two tasks to unlock the ball before redeeming it.")
            if current_level >= PET_MAX_LEVELS[item]:
                raise ValueError("This upgrade is already at its highest level.")
            cost = pet_upgrade_cost(item, current_level)
            if reward["treats"] < cost:
                raise ValueError("Complete more tasks to earn enough treat points.")
            reward["treats"] -= cost
            upgrades[item] = current_level + 1
            self._put(db, f"project:{project_id}:companion", reward)
            self._put(db, key, upgrades)
            return upgrades

    def pet_upgrades(self, project_id):
        with self._db() as db:
            self._project(db, project_id)
            return self._get(db, f"project:{project_id}:upgrades", {})

    def edit_record(self, project_id, kind, *, record_id=None, delete=False, **values):
        """CRUD through the same connection; validate the entire resulting schedule before commit."""
        if kind not in {"task", "milestone"}:
            raise ValueError("Choose task or milestone.")
        with self._write() as db:
            self._ensure_open(db, project_id)
            before = db.get_project_snapshot(project_id)
            records = before["tasks" if kind == "task" else "milestones"]
            existing = next((r for r in records if r["id"] == record_id), None)
            if record_id is not None and existing is None:
                raise ValueError("Select a record in this project.")
            table = "tasks" if kind == "task" else "milestones"
            active = self._get(db, "active_focus")
            if delete:
                affected = (
                    {record_id}
                    if kind == "task"
                    else {t["id"] for t in before["tasks"] if t["milestone_id"] == record_id}
                )
                if active and active["project_id"] == project_id and active["task_id"] in affected:
                    raise ValueError("End the affected focus session before deleting.")
                db.connection.execute(
                    f"DELETE FROM {table} WHERE project_id = ? AND id = ?", (project_id, record_id)
                )
            elif kind == "task":
                merged = {**(existing or {}), **values}
                title = required_text(merged.get("title"), "Task title")
                due = calendar_day(merged.get("due_date"), "Task deadline").isoformat()
                milestone_id = merged.get("milestone_id")
                if milestone_id not in {m["id"] for m in before["milestones"]}:
                    raise ValueError("Choose a milestone in this project.")
                priority = merged.get("priority", "normal")
                if priority not in {"high", "normal", "low"}:
                    raise ValueError("Invalid priority.")
                if existing:
                    db.connection.execute(
                        "UPDATE tasks SET title=?, due_date=?, milestone_id=? WHERE id=? AND project_id=?",
                        (title, due, milestone_id, record_id, project_id),
                    )
                else:
                    high = db.connection.execute(
                        "SELECT COALESCE(MAX(id),0) FROM tasks"
                    ).fetchone()[0]
                    earned = self._get(db, f"project:{project_id}:companion", {}).get(
                        "earned_tasks", []
                    )
                    fresh_id = max([high, *earned]) + 1
                    cursor = db.connection.execute(
                        "INSERT INTO tasks (id,project_id,milestone_id,title,due_date,status,position) VALUES (?,?,?,?,?,?,?)",
                        (
                            fresh_id,
                            project_id,
                            milestone_id,
                            title,
                            due,
                            "not_started",
                            len(before["tasks"]),
                        ),
                    )
                    record_id = cursor.lastrowid
                key = f"project:{project_id}:priorities"
                priorities = self._get(db, key, {})
                priorities[str(record_id)] = priority
                self._put(db, key, priorities)
                self._touch_tasks(db, project_id, [record_id])
            else:
                merged = {**(existing or {}), **values}
                title = required_text(merged.get("title"), "Milestone title")
                due = calendar_day(merged.get("due_date"), "Milestone deadline").isoformat()
                start = merged.get("start_date")
                start = calendar_day(start, "Milestone start").isoformat() if start else None
                reason = merged.get("rationale") or None
                if existing:
                    db.connection.execute(
                        "UPDATE milestones SET title=?,due_date=?,start_date=?,rationale=? WHERE id=? AND project_id=?",
                        (title, due, start, reason, record_id, project_id),
                    )
                else:
                    high = db.connection.execute(
                        "SELECT COALESCE(MAX(id),0) FROM milestones"
                    ).fetchone()[0]
                    earned = self._get(db, f"project:{project_id}:companion", {}).get(
                        "earned_milestones", []
                    )
                    fresh_id = max([high, *earned]) + 1
                    cursor = db.connection.execute(
                        "INSERT INTO milestones (id,project_id,title,due_date,start_date,rationale,position) VALUES (?,?,?,?,?,?,?)",
                        (
                            fresh_id,
                            project_id,
                            title,
                            due,
                            start,
                            reason,
                            len(before["milestones"]),
                        ),
                    )
                    record_id = cursor.lastrowid
            self._validate_saved(db, project_id)
            self._claim_rewards(db, project_id)
            self._sync_completion(db, project_id)
            return record_id

    @staticmethod
    def _validate_saved(db, project_id):
        """Editable projects may contain an empty milestone or no tasks while being organized."""
        snapshot = db.get_project_snapshot(project_id)
        project = snapshot["project"]
        from .validation import planning_window, prepare_milestones

        deadline, start = planning_window(project["deadline"], project.get("start_date"))
        validated_phases = []
        for phase in snapshot["milestones"]:
            end = calendar_day(phase["due_date"], "Milestone deadline")
            begin = (
                calendar_day(phase["start_date"], "Milestone start")
                if phase.get("start_date")
                else start
            )
            if end > deadline or (begin and (end < begin or (start and begin < start))):
                raise ValueError("Milestone dates must fit inside the project window.")
            tasks = [t for t in snapshot["tasks"] if t["milestone_id"] == phase["id"]]
            validated_phases.append({**phase, "tasks": tasks})
        if validated_phases:
            # Validate dependencies across the whole project, including tasks in
            # different milestones. Per-milestone validation misses cross-phase
            # ordering errors when an approved replan is committed.
            prepare_milestones(
                validated_phases,
                deadline,
                start_date=start,
                reset_status=True,
                allow_empty=True,
            )

    def replan_signature(self, project_id):
        with self._db() as db:
            return self._schedule_signature(db.get_project_snapshot(project_id))

    @staticmethod
    def _schedule_signature(snapshot):
        return hashlib.sha256(
            json.dumps(snapshot, sort_keys=True, default=str).encode()
        ).hexdigest()

    def apply_replan(self, project_id, proposal, expected_signature):
        """Apply an explicitly approved date-only proposal; reject changes since its preview."""
        with self._write() as db:
            self._ensure_open(db, project_id)
            snapshot = db.get_project_snapshot(project_id)
            if self._schedule_signature(snapshot) != expected_signature:
                raise ValueError("Project changed since preview. Generate a fresh proposal.")
            milestones = {m["id"]: m for m in snapshot["milestones"]}
            tasks = {t["id"]: t for t in snapshot["tasks"]}
            changes = proposal["task_dates"]
            pending = {
                t["id"] for t in tasks.values() if t["status"] != "done" and not t.get("skipped")
            }
            if set(map(int, changes)) != pending:
                raise ValueError("The proposal must cover every unfinished task exactly once.")
            for raw_id, due in changes.items():
                task_id = int(raw_id)
                db.connection.execute(
                    "UPDATE tasks SET due_date=? WHERE project_id=? AND id=?",
                    (calendar_day(due, "Task date").isoformat(), project_id, task_id),
                )
            phases = proposal["milestone_dates"]
            if set(map(int, phases)) != set(milestones):
                raise ValueError("The proposal must cover every milestone.")
            for raw_id, dates in phases.items():
                db.connection.execute(
                    "UPDATE milestones SET start_date=?,due_date=? WHERE project_id=? AND id=?",
                    (dates["start_date"], dates["due_date"], project_id, int(raw_id)),
                )
            db.connection.execute(
                "UPDATE projects SET deadline=? WHERE id=?", (proposal["deadline"], project_id)
            )
            self._validate_saved(db, project_id)
            self._touch_tasks(db, project_id, pending)
