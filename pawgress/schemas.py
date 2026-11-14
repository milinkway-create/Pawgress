"""Typed record contracts matching SQLite rows (no second persistence model).

These TypedDicts describe values returned by db.py. Validation remains at the
planner/database boundaries; constructing a type does not validate user input.
"""

from typing import Literal, TypedDict, get_args

TaskStatus = Literal["not_started", "in_progress", "blocked", "done"]
TASK_STATUSES = frozenset(get_args(TaskStatus))
ProgressStatus = Literal["on_track", "at_risk", "behind", "insufficient_data"]


class Project(TypedDict):
    id: int
    goal: str
    deadline: str
    start_date: str | None
    created_at: str


class Milestone(TypedDict):
    id: int
    project_id: int
    title: str
    due_date: str
    start_date: str | None
    rationale: str | None
    position: int


class Task(TypedDict):
    id: int
    project_id: int
    milestone_id: int
    title: str
    due_date: str
    status: TaskStatus
    position: int
    estimated_minutes: int | None
    duration_days: int
    depends_on: list[int]
    estimated_cost: float | None
    daily_work: list[dict[str, int | str]]
    completed_at: str | None
    skipped: bool
    deleted: bool


class FocusSession(TypedDict):
    id: int
    project_id: int
    task_id: int
    started_at: str
    ended_at: str
    duration_seconds: int
