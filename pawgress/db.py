"""Local SQLite storage for the Pawgress prototype.

Record contract documented in ``schemas.py``:

* Project: id, goal, deadline (YYYY-MM-DD), optional start_date, created_at.
* Milestone: id, project_id, title, optional start_date/rationale, due_date, position.
* Task: id, project_id, milestone_id, title, due_date, status, position,
  estimated_minutes, completed_at.
* FocusSession: id, project_id, task_id, started_at, ended_at,
  duration_seconds. Times have an explicit UTC offset.

Task status is one of ``not_started``, ``in_progress``, ``blocked``, ``done``.
Methods return plain dictionaries so a Streamlit screen, a Pydantic schema,
or an agent tool can consume them without another database dependency.

Call ``create_project_with_plan`` only after the user approves a generated
plan. In Streamlit, trigger this on the explicit Save button and guard against
repeating the action on a script rerun. Historical dates are accepted so
synthetic classroom scenarios can be tested; the UI may require future dates
when creating a new project.
The nested plan format is:

    [{"title": "Research", "due_date": "2026-11-08", "tasks": [
        {"title": "Find sources", "due_date": "2026-11-04"}
    ]}]

The module uses only the Python standard library. A SQLite database is local
to the computer running the app; sharing code through GitHub does not share
the database with other team members.
"""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Sequence
from contextlib import contextmanager
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any
from uuid import uuid4

from .schemas import TASK_STATUSES, FocusSession, Milestone, Project, Task
from .validation import (
    calendar_day,
    planning_window,
    prepare_milestones,
    required_text,
    utc_timestamp,
)

DEFAULT_DB_PATH = Path(__file__).resolve().parent.parent / "data" / "local" / "pawgress.sqlite3"


class PawgressDB:
    """One database connection per app operation or Streamlit script run.

    Use ``with PawgressDB() as db:`` to ensure that the connection is closed.
    A ``:memory:`` path is supported for tests and lasts for this object's life.
    """

    def __init__(self, path: str | Path = DEFAULT_DB_PATH):
        if str(path) != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.connection = sqlite3.connect(str(path), timeout=10)
        self.connection.row_factory = sqlite3.Row
        self.connection.execute("PRAGMA foreign_keys = ON")
        self._initialize()

    def __enter__(self) -> PawgressDB:
        return self

    def __exit__(self, exc_type: Any, exc_value: Any, traceback: Any) -> None:
        self.close()

    def close(self) -> None:
        self.connection.close()

    @contextmanager
    def transaction(self):
        """Compose DB operations without committing an enclosing workspace action.

        A savepoint keeps nested methods atomic; only its owner commits. The
        outer write lock is acquired before reading receipts or reward claims.
        """
        nested = self.connection.in_transaction
        savepoint = "pawgress_" + uuid4().hex
        self.connection.execute(f"SAVEPOINT {savepoint}" if nested else "BEGIN IMMEDIATE")
        try:
            yield
            if nested:
                self.connection.execute(f"RELEASE SAVEPOINT {savepoint}")
            else:
                self.connection.commit()
        except BaseException:
            if nested:
                self.connection.execute(f"ROLLBACK TO SAVEPOINT {savepoint}")
                self.connection.execute(f"RELEASE SAVEPOINT {savepoint}")
            else:
                self.connection.rollback()
            raise

    def _initialize(self) -> None:
        statements = (
            """CREATE TABLE IF NOT EXISTS projects (
                id INTEGER PRIMARY KEY,
                goal TEXT NOT NULL CHECK (length(trim(goal)) > 0),
                deadline TEXT NOT NULL,
                start_date TEXT,
                created_at TEXT NOT NULL
            )""",
            """CREATE TABLE IF NOT EXISTS milestones (
                id INTEGER PRIMARY KEY,
                project_id INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
                title TEXT NOT NULL CHECK (length(trim(title)) > 0),
                due_date TEXT NOT NULL,
                start_date TEXT,
                rationale TEXT,
                position INTEGER NOT NULL
            )""",
            """CREATE TABLE IF NOT EXISTS tasks (
                id INTEGER PRIMARY KEY,
                project_id INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
                milestone_id INTEGER NOT NULL REFERENCES milestones(id) ON DELETE CASCADE,
                title TEXT NOT NULL CHECK (length(trim(title)) > 0),
                due_date TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'not_started'
                    CHECK (status IN ('not_started', 'in_progress', 'blocked', 'done')),
                position INTEGER NOT NULL,
                estimated_minutes INTEGER CHECK (estimated_minutes IS NULL OR estimated_minutes > 0),
                duration_days INTEGER NOT NULL DEFAULT 1 CHECK (duration_days > 0),
                dependencies TEXT NOT NULL DEFAULT '[]',
                estimated_cost REAL CHECK (estimated_cost IS NULL OR estimated_cost >= 0),
                daily_work TEXT NOT NULL DEFAULT '[]',
                completed_at TEXT
            )""",
            """CREATE TABLE IF NOT EXISTS focus_sessions (
                id INTEGER PRIMARY KEY,
                project_id INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
                task_id INTEGER NOT NULL REFERENCES tasks(id) ON DELETE CASCADE,
                started_at TEXT NOT NULL,
                ended_at TEXT NOT NULL,
                duration_seconds INTEGER NOT NULL CHECK (duration_seconds > 0)
            )""",
            "CREATE INDEX IF NOT EXISTS idx_milestones_project ON milestones(project_id)",
            "CREATE INDEX IF NOT EXISTS idx_tasks_project ON tasks(project_id)",
            "CREATE INDEX IF NOT EXISTS idx_sessions_project ON focus_sessions(project_id)",
        )
        with self.transaction():
            for statement in statements:
                self.connection.execute(statement)
            # Nullable additions preserve existing workspaces without inventing
            # start dates or timing explanations for older plans.
            for table, additions in {
                "projects": ("start_date",),
                "milestones": ("start_date", "rationale"),
                "tasks": (
                    "duration_days",
                    "dependencies",
                    "estimated_cost",
                    "daily_work",
                    "skipped",
                    "deleted",
                ),
            }.items():
                columns = {
                    row["name"] for row in self.connection.execute(f"PRAGMA table_info({table})")
                }
                for column in additions:
                    if column not in columns:
                        definition = (
                            "INTEGER NOT NULL DEFAULT 1 CHECK (duration_days > 0)"
                            if column == "duration_days"
                            else "TEXT NOT NULL DEFAULT '[]'"
                            if column == "dependencies"
                            else "REAL CHECK (estimated_cost IS NULL OR estimated_cost >= 0)"
                            if column == "estimated_cost"
                            else "TEXT NOT NULL DEFAULT '[]'"
                            if column == "daily_work"
                            else "INTEGER NOT NULL DEFAULT 0 CHECK (skipped IN (0, 1))"
                            if column == "skipped"
                            else "INTEGER NOT NULL DEFAULT 0 CHECK (deleted IN (0, 1))"
                            if column == "deleted"
                            else "TEXT"
                        )
                        self.connection.execute(
                            f"ALTER TABLE {table} ADD COLUMN {column} {definition}"
                        )

    def create_project(
        self, goal: str, deadline: str | date, *, start_date: str | date | None = None
    ) -> int:
        """Save a project shell; call save_plan after the user approves a draft."""
        goal = required_text(goal, "goal")
        deadline_text = calendar_day(deadline, "deadline").isoformat()
        _, start = planning_window(deadline_text, start_date)
        with self.transaction():
            cursor = self.connection.execute(
                "INSERT INTO projects (goal, deadline, start_date, created_at) VALUES (?, ?, ?, ?)",
                (
                    goal,
                    deadline_text,
                    start.isoformat() if start else None,
                    datetime.now(timezone.utc).isoformat(timespec="seconds"),
                ),
            )
        return int(cursor.lastrowid)

    def save_plan(
        self, project_id: int, milestones: Sequence[Any], *, allow_past_dates: bool = False
    ) -> dict[str, list[int]]:
        """Save one approved, nested plan atomically to an existing project.

        Repeated calls for a project with a plan raise ValueError so a Streamlit
        rerun cannot duplicate milestones and tasks accidentally.
        """
        project = self.get_project(project_id)
        if project is None:
            raise KeyError(f"project {project_id} does not exist")
        prepared = prepare_milestones(
            milestones,
            project["deadline"],
            start_date=(
                project.get("start_date")
                if allow_past_dates
                else max(
                    date.today(),
                    calendar_day(project["start_date"], "Project start date")
                    if project.get("start_date")
                    else date.today(),
                )
            ),
        )
        with self.transaction():
            already_saved = self.connection.execute(
                "SELECT 1 FROM milestones WHERE project_id = ? LIMIT 1", (project_id,)
            ).fetchone()
            if already_saved:
                raise ValueError("This project already has a plan")
            return self._insert_plan(project_id, prepared)

    def create_project_with_plan(
        self,
        goal: str,
        deadline: str | date,
        milestones: Sequence[Any],
        *,
        allow_past_dates: bool = False,
        start_date: str | date | None = None,
    ) -> int:
        """Create project and approved plan in a single transaction.

        Set allow_past_dates=True only for explicitly historical test fixtures.
        """
        goal = required_text(goal, "goal")
        deadline_text = calendar_day(deadline, "deadline").isoformat()
        _, start = planning_window(deadline_text, start_date)
        lower_bound = start if allow_past_dates else max(date.today(), start or date.today())
        prepared = prepare_milestones(milestones, deadline_text, start_date=lower_bound)
        with self.transaction():
            cursor = self.connection.execute(
                "INSERT INTO projects (goal, deadline, start_date, created_at) VALUES (?, ?, ?, ?)",
                (
                    goal,
                    deadline_text,
                    start.isoformat() if start else None,
                    datetime.now(timezone.utc).isoformat(timespec="seconds"),
                ),
            )
            project_id = int(cursor.lastrowid)
            self._insert_plan(project_id, prepared)
        return project_id

    def _insert_plan(
        self, project_id: int, milestones: list[dict[str, Any]]
    ) -> dict[str, list[int]]:
        milestone_ids: list[int] = []
        task_ids: list[int] = []
        task_id_by_title = {
            task["title"]: None for milestone in milestones for task in milestone["tasks"]
        }
        task_dependency_titles = []
        for milestone_position, milestone in enumerate(milestones):
            cursor = self.connection.execute(
                "INSERT INTO milestones (project_id, title, due_date, start_date, rationale, position) VALUES (?, ?, ?, ?, ?, ?)",
                (
                    project_id,
                    milestone["title"],
                    milestone["due_date"],
                    milestone.get("start_date"),
                    milestone.get("rationale"),
                    milestone_position,
                ),
            )
            milestone_id = int(cursor.lastrowid)
            milestone_ids.append(milestone_id)
            for task_position, task in enumerate(milestone["tasks"]):
                cursor = self.connection.execute(
                    """INSERT INTO tasks
                    (project_id, milestone_id, title, due_date, status, position, estimated_minutes, duration_days, dependencies, estimated_cost, daily_work, completed_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, '[]', ?, ?, ?)""",
                    (
                        project_id,
                        milestone_id,
                        task["title"],
                        task["due_date"],
                        task["status"],
                        task_position,
                        task.get("estimated_minutes"),
                        task.get("duration_days", 1),
                        task.get("estimated_cost"),
                        json.dumps(task.get("daily_work", [])),
                        None,
                    ),
                )
                task_id = int(cursor.lastrowid)
                task_ids.append(task_id)
                task_id_by_title[task["title"]] = task_id
                task_dependency_titles.append((task_id, task.get("depends_on", [])))
        for task_id, dependencies in task_dependency_titles:
            dependency_ids = [
                task_id_by_title[value] if isinstance(value, str) else value
                for value in dependencies
            ]
            self.connection.execute(
                "UPDATE tasks SET dependencies = ? WHERE id = ? AND project_id = ?",
                (json.dumps(dependency_ids), task_id, project_id),
            )
        return {"milestone_ids": milestone_ids, "task_ids": task_ids}

    def get_project(self, project_id: int) -> Project | None:
        row = self.connection.execute(
            "SELECT * FROM projects WHERE id = ?", (project_id,)
        ).fetchone()
        return dict(row) if row else None

    def update_project(
        self,
        project_id,
        *,
        goal=None,
        deadline=None,
        start_date=...,
        milestone_changes=None,
        task_changes=None,
    ):
        """Edit existing content/dates in place; validate everything before any write."""
        milestone_changes = {} if milestone_changes is None else milestone_changes
        task_changes = {} if task_changes is None else task_changes
        if not isinstance(milestone_changes, dict) or not isinstance(task_changes, dict):
            raise ValueError("Project changes must be dictionaries keyed by saved IDs.")
        with self.transaction():
            snapshot = self.get_project_snapshot(project_id)
            project = snapshot["project"]
            goal = required_text(project["goal"] if goal is None else goal, "Goal")
            deadline = calendar_day(
                project["deadline"] if deadline is None else deadline, "Project deadline"
            ).isoformat()
            start_date = project.get("start_date") if start_date is ... else start_date
            _, start = planning_window(deadline, start_date)
            milestones, tasks = snapshot["milestones"], snapshot["tasks"]
            if milestone_changes.keys() - {m["id"] for m in milestones} or task_changes.keys() - {
                t["id"] for t in tasks
            }:
                raise ValueError("Only records in the selected project can be edited.")
            for changes in task_changes.values():
                if not isinstance(changes, dict) or changes.keys() - {"title", "due_date"}:
                    raise ValueError("Task changes may contain only title and due_date.")
            edited = []
            for milestone in milestones:
                changes = milestone_changes.get(milestone["id"], {})
                if not isinstance(changes, dict) or changes.keys() - {
                    "title",
                    "start_date",
                    "due_date",
                    "rationale",
                }:
                    raise ValueError(
                        "Milestone changes may contain only title, dates and rationale."
                    )
                edited.append(
                    {
                        **milestone,
                        **changes,
                        "tasks": [
                            {**task, **task_changes.get(task["id"], {})}
                            for task in tasks
                            if task["milestone_id"] == milestone["id"]
                        ],
                    }
                )
            clean = prepare_milestones(
                edited, deadline, start_date=start, reset_status=True, allow_empty=True
            )
            self.connection.execute(
                "UPDATE projects SET goal = ?, deadline = ?, start_date = ? WHERE id = ?",
                (goal, deadline, start.isoformat() if start else None, project_id),
            )
            for milestone, phase in zip(edited, clean):
                self.connection.execute(
                    "UPDATE milestones SET title = ?, start_date = ?, due_date = ?, rationale = ? WHERE id = ? AND project_id = ?",
                    (
                        phase["title"],
                        phase.get("start_date"),
                        phase["due_date"],
                        phase.get("rationale"),
                        milestone["id"],
                        project_id,
                    ),
                )
                for task, validated in zip(milestone["tasks"], phase["tasks"]):
                    self.connection.execute(
                        "UPDATE tasks SET title = ?, due_date = ? WHERE id = ? AND project_id = ?",
                        (validated["title"], validated["due_date"], task["id"], project_id),
                    )
        return self.get_project(project_id)

    def update_project_dates(self, project_id, deadline, *, milestone_dates=None, task_dates=None):
        """Backward-compatible date-only entry point over the same edit transaction."""
        if task_dates is not None and not isinstance(task_dates, dict):
            raise ValueError("Timeline changes must be dictionaries keyed by saved IDs.")
        snapshot = self.get_project_snapshot(project_id)
        current_tasks = {task["id"]: task for task in snapshot["tasks"]}
        for raw_id, proposed_due in (task_dates or {}).items():
            task_id = int(raw_id)
            task = current_tasks.get(task_id)
            if task and (task["status"] == "done" or task.get("skipped")):
                if calendar_day(proposed_due, "Task deadline").isoformat() != task["due_date"]:
                    raise ValueError("Completed and unnecessary task dates must remain unchanged.")
        return self.update_project(
            project_id,
            deadline=deadline,
            milestone_changes=milestone_dates,
            task_changes={key: {"due_date": value} for key, value in (task_dates or {}).items()},
        )

    def delete_project(self, project_id):
        """Delete one project and its dependent rows through SQLite foreign keys."""
        with self.transaction():
            if self.get_project(project_id) is None:
                raise KeyError(f"Project {project_id} does not exist.")
            self.connection.execute("DELETE FROM projects WHERE id = ?", (project_id,))

    def list_projects(self) -> list[Project]:
        rows = self.connection.execute("SELECT * FROM projects ORDER BY id DESC").fetchall()
        return [dict(row) for row in rows]

    def list_milestones(self, project_id: int) -> list[Milestone]:
        rows = self.connection.execute(
            "SELECT * FROM milestones WHERE project_id = ? ORDER BY position, id", (project_id,)
        ).fetchall()
        return [dict(row) for row in rows]

    def list_tasks(self, project_id: int, *, include_deleted: bool = False) -> list[Task]:
        deleted_clause = "" if include_deleted else " AND deleted = 0"
        rows = self.connection.execute(
            f"""SELECT * FROM tasks WHERE project_id = ?{deleted_clause}
            ORDER BY due_date, milestone_id, position, id""",
            (project_id,),
        ).fetchall()
        tasks = [dict(row) for row in rows]
        for task in tasks:
            task["depends_on"] = json.loads(task.pop("dependencies", "[]"))
            task["daily_work"] = json.loads(task.get("daily_work") or "[]")
            task["skipped"] = bool(task.get("skipped"))
            task["deleted"] = bool(task.get("deleted"))
        return tasks

    def get_task(self, project_id: int, task_id: int) -> Task | None:
        row = self.connection.execute(
            "SELECT * FROM tasks WHERE project_id = ? AND id = ?", (project_id, task_id)
        ).fetchone()
        if row is None:
            return None
        task = dict(row)
        task["depends_on"] = json.loads(task.pop("dependencies", "[]"))
        task["daily_work"] = json.loads(task.get("daily_work") or "[]")
        task["skipped"] = bool(task.get("skipped"))
        task["deleted"] = bool(task.get("deleted"))
        return task

    def update_task_status(self, project_id: int, task_id: int, status: str) -> dict[str, Any]:
        """Update only a task in the given project; focus time never calls this."""
        if not isinstance(status, str) or status not in TASK_STATUSES:
            raise ValueError(f"Unknown task status: {status!r}")
        with self.transaction():
            current = self.get_task(project_id, task_id)
            if current is None or current.get("deleted"):
                raise KeyError(f"task {task_id} is not in project {project_id}")
            if status == "done":
                if current.get("skipped"):
                    raise ValueError(
                        "A skipped task cannot be completed until it is marked required."
                    )
                all_tasks = {task["id"]: task for task in self.list_tasks(project_id)}
                unmet = [
                    all_tasks[dependency_id]["title"]
                    for dependency_id in all_tasks[task_id].get("depends_on", [])
                    if dependency_id in all_tasks
                    and all_tasks[dependency_id]["status"] != "done"
                    and not all_tasks[dependency_id].get("skipped")
                ]
                if unmet:
                    raise ValueError("Complete or skip prerequisite(s) first: " + ", ".join(unmet))
            completed_at = (
                current["completed_at"] or datetime.now(timezone.utc).isoformat(timespec="seconds")
                if status == "done"
                else None
            )
            self.connection.execute(
                "UPDATE tasks SET status = ?, completed_at = ? WHERE project_id = ? AND id = ?",
                (status, completed_at, project_id, task_id),
            )
        updated = self.get_task(project_id, task_id)
        assert updated is not None
        return updated

    def set_task_skipped(self, project_id: int, task_id: int, skipped: bool) -> dict[str, Any]:
        if not isinstance(skipped, bool):
            raise ValueError("Skipped state must be true or false.")
        with self.transaction():
            current = self.get_task(project_id, task_id)
            if current is None or current.get("deleted"):
                raise KeyError(f"task {task_id} is not in project {project_id}")
            self.connection.execute(
                "UPDATE tasks SET skipped = ? WHERE project_id = ? AND id = ?",
                (int(skipped), project_id, task_id),
            )
        updated = self.get_task(project_id, task_id)
        assert updated is not None
        return updated

    def delete_tasks(self, project_id: int, task_ids: Sequence[int]) -> None:
        ids = set(task_ids)
        if not ids:
            raise ValueError("Select at least one task.")
        with self.transaction():
            owned_ids = {task["id"] for task in self.list_tasks(project_id)}
            missing = ids - owned_ids
            if missing:
                raise KeyError(f"Task(s) not in project {project_id}: {sorted(missing)}")
            self.connection.executemany(
                "UPDATE tasks SET deleted = 1, skipped = 1 WHERE project_id = ? AND id = ?",
                [(project_id, task_id) for task_id in ids],
            )

    def record_focus_session(
        self,
        project_id: int,
        task_id: int,
        started_at: datetime | str,
        ended_at: datetime | str,
    ) -> int:
        """Record time spent on a task without changing its completion status."""
        start = utc_timestamp(started_at, "started_at")
        end = utc_timestamp(ended_at, "ended_at")
        duration = int((end - start).total_seconds())
        if duration < 1:
            raise ValueError("Focus session must last at least one second")
        with self.transaction():
            task = self.get_task(project_id, task_id)
            if task is None or task.get("deleted"):
                raise KeyError(f"task {task_id} is not in project {project_id}")
            cursor = self.connection.execute(
                """INSERT INTO focus_sessions
                (project_id, task_id, started_at, ended_at, duration_seconds)
                VALUES (?, ?, ?, ?, ?)""",
                (project_id, task_id, start.isoformat(), end.isoformat(), duration),
            )
        return int(cursor.lastrowid)

    def list_focus_sessions(self, project_id: int) -> list[FocusSession]:
        rows = self.connection.execute(
            "SELECT * FROM focus_sessions WHERE project_id = ? ORDER BY started_at, id",
            (project_id,),
        ).fetchall()
        return [dict(row) for row in rows]

    def get_project_snapshot(self, project_id: int) -> dict[str, Any]:
        """Return a read-only snapshot for the screen or agent tool."""
        project = self.get_project(project_id)
        if project is None:
            raise KeyError(f"project {project_id} does not exist")
        return {
            "project": project,
            "milestones": self.list_milestones(project_id),
            "tasks": self.list_tasks(project_id),
            "deleted_tasks": [
                task
                for task in self.list_tasks(project_id, include_deleted=True)
                if task.get("deleted")
            ],
            "focus_sessions": self.list_focus_sessions(project_id),
        }
