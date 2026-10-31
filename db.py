"""Local SQLite storage for the Pawgress prototype.

Record contract documented in ``schemas.py``:

* Project: id, goal, deadline (YYYY-MM-DD), created_at.
* Milestone: id, project_id, title, due_date, position.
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

from collections.abc import Mapping, Sequence
from contextlib import contextmanager
from uuid import uuid4
from datetime import date, datetime, timezone
from pathlib import Path
import re
import sqlite3
from typing import Any, get_args
from schemas import TaskStatus


DEFAULT_DB_PATH = Path(__file__).resolve().parent / "data" / "local" / "pawgress.sqlite3"
TASK_STATUSES = frozenset(get_args(TaskStatus))
_DATE_PATTERN = re.compile(r"\d{4}-\d{2}-\d{2}\Z")


def _date_string(value: str | date, field: str) -> str:
    if isinstance(value, datetime):
        raise ValueError(f"{field} must be a date, not a date and time")
    if isinstance(value, date):
        return value.isoformat()
    if not isinstance(value, str) or not _DATE_PATTERN.fullmatch(value):
        raise ValueError(f"{field} must use YYYY-MM-DD")
    try:
        return date.fromisoformat(value).isoformat()
    except ValueError as exc:
        raise ValueError(f"{field} must be a real calendar date") from exc


def _text(value: Any, field: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{field} must be nonempty text")
    return value.strip()


def _record(value: Any, field: str) -> Mapping[str, Any]:
    # A teammate's Pydantic model can be passed without importing schemas.py.
    if hasattr(value, "model_dump"):
        value = value.model_dump(mode="json")
    if not isinstance(value, Mapping):
        raise ValueError(f"{field} must be a dictionary or Pydantic model")
    return value


def _datetime_utc(value: datetime | str, field: str) -> datetime:
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00")) if isinstance(value, str) else value
    except ValueError as exc:
        raise ValueError(f"{field} must be an ISO date and time") from exc
    if not isinstance(parsed, datetime) or parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError(f"{field} must include a time zone")
    return parsed.astimezone(timezone.utc)


def _prepare_plan(
    milestones: Sequence[Any], project_deadline: str, *, allow_past_dates: bool = False
) -> list[dict[str, Any]]:
    if isinstance(milestones, (str, bytes, Mapping)) or not isinstance(milestones, Sequence) or not milestones:
        raise ValueError("The approved plan needs at least one milestone")
    today = date.today().isoformat()
    if not allow_past_dates and project_deadline < today:
        raise ValueError("A new project's deadline cannot be in the past")

    prepared: list[dict[str, Any]] = []
    for milestone_index, raw_milestone in enumerate(milestones, start=1):
        milestone = _record(raw_milestone, f"milestone {milestone_index}")
        title = _text(milestone.get("title"), f"milestone {milestone_index} title")
        due = _date_string(milestone.get("due_date"), f"milestone {milestone_index} due_date")
        if due > project_deadline:
            raise ValueError(f"milestone {milestone_index} is after the project deadline")
        if not allow_past_dates and due < today:
            raise ValueError(f"milestone {milestone_index} is already past due")

        raw_tasks = milestone.get("tasks")
        if isinstance(raw_tasks, (str, bytes, Mapping)) or not isinstance(raw_tasks, Sequence) or not raw_tasks:
            raise ValueError(f"milestone {milestone_index} needs at least one task")
        tasks: list[dict[str, Any]] = []
        for task_index, raw_task in enumerate(raw_tasks, start=1):
            task = _record(raw_task, f"task {task_index} of milestone {milestone_index}")
            task_title = _text(task.get("title"), f"task {task_index} title")
            task_due = _date_string(task.get("due_date"), f"task {task_index} due_date")
            if task_due > due:
                raise ValueError(f"task {task_index} is after its milestone")
            if not allow_past_dates and task_due < today:
                raise ValueError(f"task {task_index} is already past due")
            status = task.get("status", "not_started")
            if status != "not_started":
                raise ValueError(
                    f"task {task_index} in a new plan must start as 'not_started'; "
                    "users confirm later status changes separately"
                )
            estimate = task.get("estimated_minutes")
            if estimate is not None and (isinstance(estimate, bool) or not isinstance(estimate, int) or estimate <= 0):
                raise ValueError(f"task {task_index} estimated_minutes must be a positive integer")
            tasks.append({
                "title": task_title,
                "due_date": task_due,
                "status": status,
                "estimated_minutes": estimate,
            })
        prepared.append({"title": title, "due_date": due, "tasks": tasks})
    return prepared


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
                created_at TEXT NOT NULL
            )""",
            """CREATE TABLE IF NOT EXISTS milestones (
                id INTEGER PRIMARY KEY,
                project_id INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
                title TEXT NOT NULL CHECK (length(trim(title)) > 0),
                due_date TEXT NOT NULL,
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

    def create_project(self, goal: str, deadline: str | date) -> int:
        """Save a project shell; call save_plan after the user approves a draft."""
        goal = _text(goal, "goal")
        deadline_text = _date_string(deadline, "deadline")
        with self.transaction():
            cursor = self.connection.execute(
                "INSERT INTO projects (goal, deadline, created_at) VALUES (?, ?, ?)",
                (goal, deadline_text, datetime.now(timezone.utc).isoformat(timespec="seconds")),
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
        prepared = _prepare_plan(milestones, project["deadline"], allow_past_dates=allow_past_dates)
        with self.transaction():
            already_saved = self.connection.execute(
                "SELECT 1 FROM milestones WHERE project_id = ? LIMIT 1", (project_id,)
            ).fetchone()
            if already_saved:
                raise ValueError("This project already has a plan")
            return self._insert_plan(project_id, prepared)

    def create_project_with_plan(
        self, goal: str, deadline: str | date, milestones: Sequence[Any],
        *, allow_past_dates: bool = False,
    ) -> int:
        """Create project and approved plan in a single transaction.

        Set allow_past_dates=True only for explicitly historical test fixtures.
        """
        goal = _text(goal, "goal")
        deadline_text = _date_string(deadline, "deadline")
        prepared = _prepare_plan(milestones, deadline_text, allow_past_dates=allow_past_dates)
        with self.transaction():
            cursor = self.connection.execute(
                "INSERT INTO projects (goal, deadline, created_at) VALUES (?, ?, ?)",
                (goal, deadline_text, datetime.now(timezone.utc).isoformat(timespec="seconds")),
            )
            project_id = int(cursor.lastrowid)
            self._insert_plan(project_id, prepared)
        return project_id

    def _insert_plan(self, project_id: int, milestones: list[dict[str, Any]]) -> dict[str, list[int]]:
        milestone_ids: list[int] = []
        task_ids: list[int] = []
        for milestone_position, milestone in enumerate(milestones):
            cursor = self.connection.execute(
                "INSERT INTO milestones (project_id, title, due_date, position) VALUES (?, ?, ?, ?)",
                (project_id, milestone["title"], milestone["due_date"], milestone_position),
            )
            milestone_id = int(cursor.lastrowid)
            milestone_ids.append(milestone_id)
            for task_position, task in enumerate(milestone["tasks"]):
                cursor = self.connection.execute(
                    """INSERT INTO tasks
                    (project_id, milestone_id, title, due_date, status, position, estimated_minutes, completed_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                    (
                        project_id, milestone_id, task["title"], task["due_date"],
                        task["status"], task_position, task["estimated_minutes"], None,
                    ),
                )
                task_ids.append(int(cursor.lastrowid))
        return {"milestone_ids": milestone_ids, "task_ids": task_ids}

    def get_project(self, project_id: int) -> dict[str, Any] | None:
        row = self.connection.execute("SELECT * FROM projects WHERE id = ?", (project_id,)).fetchone()
        return dict(row) if row else None

    def list_projects(self) -> list[dict[str, Any]]:
        rows = self.connection.execute("SELECT * FROM projects ORDER BY id DESC").fetchall()
        return [dict(row) for row in rows]

    def list_milestones(self, project_id: int) -> list[dict[str, Any]]:
        rows = self.connection.execute(
            "SELECT * FROM milestones WHERE project_id = ? ORDER BY position, id", (project_id,)
        ).fetchall()
        return [dict(row) for row in rows]

    def list_tasks(self, project_id: int) -> list[dict[str, Any]]:
        rows = self.connection.execute(
            """SELECT * FROM tasks WHERE project_id = ?
            ORDER BY due_date, milestone_id, position, id""", (project_id,)
        ).fetchall()
        return [dict(row) for row in rows]

    def get_task(self, project_id: int, task_id: int) -> dict[str, Any] | None:
        row = self.connection.execute(
            "SELECT * FROM tasks WHERE project_id = ? AND id = ?", (project_id, task_id)
        ).fetchone()
        return dict(row) if row else None

    def update_task_status(self, project_id: int, task_id: int, status: str) -> dict[str, Any]:
        """Update only a task in the given project; focus time never calls this."""
        if not isinstance(status, str) or status not in TASK_STATUSES:
            raise ValueError(f"Unknown task status: {status!r}")
        with self.transaction():
            current = self.get_task(project_id, task_id)
            if current is None:
                raise KeyError(f"task {task_id} is not in project {project_id}")
            completed_at = (
                current["completed_at"] or datetime.now(timezone.utc).isoformat(timespec="seconds")
                if status == "done" else None
            )
            self.connection.execute(
                "UPDATE tasks SET status = ?, completed_at = ? WHERE project_id = ? AND id = ?",
                (status, completed_at, project_id, task_id),
            )
        updated = self.get_task(project_id, task_id)
        assert updated is not None
        return updated

    def record_focus_session(
        self, project_id: int, task_id: int,
        started_at: datetime | str, ended_at: datetime | str,
    ) -> int:
        """Record time spent on a task without changing its completion status."""
        start = _datetime_utc(started_at, "started_at")
        end = _datetime_utc(ended_at, "ended_at")
        duration = int((end - start).total_seconds())
        if duration < 1:
            raise ValueError("Focus session must last at least one second")
        with self.transaction():
            if self.get_task(project_id, task_id) is None:
                raise KeyError(f"task {task_id} is not in project {project_id}")
            cursor = self.connection.execute(
                """INSERT INTO focus_sessions
                (project_id, task_id, started_at, ended_at, duration_seconds)
                VALUES (?, ?, ?, ?, ?)""",
                (project_id, task_id, start.isoformat(), end.isoformat(), duration),
            )
        return int(cursor.lastrowid)

    def list_focus_sessions(self, project_id: int) -> list[dict[str, Any]]:
        rows = self.connection.execute(
            "SELECT * FROM focus_sessions WHERE project_id = ? ORDER BY started_at, id", (project_id,)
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
            "focus_sessions": self.list_focus_sessions(project_id),
        }


# A short alias for teammates who prefer ``from db import Database``.
Database = PawgressDB
