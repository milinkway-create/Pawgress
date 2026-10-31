"""Typed record contracts matching SQLite rows (no second persistence model).

These TypedDicts describe values returned by db.py. Validation remains at the
planner/database boundaries; constructing a type does not validate user input.
"""
from typing import Literal, TypedDict

TaskStatus = Literal['not_started', 'in_progress', 'blocked', 'done']


class Project(TypedDict):
    id: int
    goal: str
    deadline: str
    created_at: str


class Milestone(TypedDict):
    id: int
    project_id: int
    title: str
    due_date: str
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
    completed_at: str | None


class FocusSession(TypedDict):
    id: int
    project_id: int
    task_id: int
    started_at: str
    ended_at: str
    duration_seconds: int


class ProgressAssessment(TypedDict):
    status: Literal['on_track', 'at_risk', 'behind', 'insufficient_data']
    reason: str
    as_of: str
    total_tasks: int
    completed_tasks: int
    percent_complete: float
    overdue_task_ids: list[int]
    due_soon_task_ids: list[int]
    blocked_task_ids: list[int]
