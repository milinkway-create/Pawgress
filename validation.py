"""Shared input rules for planning, storage, progress and focus timestamps."""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from datetime import date, datetime, timezone
from typing import Any

DATE_PATTERN = r"^[0-9]{4}-[0-9]{2}-[0-9]{2}$"


def calendar_day(value: Any, field: str) -> date:
    if isinstance(value, datetime):
        raise ValueError(f"{field} must be a date, not a date and time")
    if isinstance(value, date):
        return value
    if not isinstance(value, str) or not re.fullmatch(DATE_PATTERN, value):
        raise ValueError(f"{field} must use YYYY-MM-DD")
    try:
        return date.fromisoformat(value)
    except ValueError as exc:
        raise ValueError(f"{field} must be a real calendar date") from exc


def required_text(value: Any, field: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{field} must be nonempty text")
    return value.strip()


def utc_timestamp(value: datetime | str, field: str) -> datetime:
    try:
        parsed = (
            datetime.fromisoformat(value.replace("Z", "+00:00"))
            if isinstance(value, str)
            else value
        )
    except ValueError as exc:
        raise ValueError(f"{field} must be an ISO date and time") from exc
    if not isinstance(parsed, datetime) or parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError(f"{field} must include a time zone")
    return parsed.astimezone(timezone.utc)


def _record(value: Any, field: str) -> Mapping:
    if hasattr(value, "model_dump"):
        value = value.model_dump(mode="json")
    if not isinstance(value, Mapping):
        raise ValueError(f"{field} must be a dictionary or Pydantic model")
    return value


def planning_window(deadline: Any, start_date: Any = None) -> tuple[date, date | None]:
    deadline = calendar_day(deadline, "Project deadline")
    start = calendar_day(start_date, "Start date") if start_date is not None else None
    if start is not None and deadline < start:
        raise ValueError("Project deadline cannot be in the past (before the start date).")
    return deadline, start


def prepare_milestones(
    milestones: Any,
    deadline: Any,
    *,
    start_date: Any = None,
    reset_status: bool = False,
    require_schedule: bool = False,
    allow_empty: bool = False,
) -> list[dict[str, Any]]:
    """Validate once with the same rules at each boundary.

    Model drafts reset completion claims. Storage rejects non-new task states.
    Estimates survive either path; task/date validation has one implementation.
    """
    deadline, start = planning_window(deadline, start_date)
    if (
        not isinstance(milestones, Sequence)
        or isinstance(milestones, (str, bytes))
        or (not milestones and not allow_empty)
    ):
        raise ValueError("Plan must contain at least one milestone in a milestones list.")
    clean = []
    for index, raw in enumerate(milestones, 1):
        milestone = _record(raw, f"Milestone {index}")
        title = required_text(milestone.get("title"), f"Milestone {index} title")
        due = calendar_day(milestone.get("due_date"), f"Milestone {index} due_date")
        if due > deadline:
            raise ValueError(f"Milestone '{title}' is after the project deadline.")
        if start is not None and due < start:
            raise ValueError(f"Milestone '{title}' is already past due (before the start date).")
        phase_start = None
        if require_schedule or milestone.get("start_date") is not None:
            phase_start = calendar_day(
                milestone.get("start_date"), f"Milestone '{title}' start_date"
            )
            if phase_start > due:
                raise ValueError(f"Milestone '{title}' starts after it ends.")
            if start is not None and phase_start < start:
                raise ValueError(f"Milestone '{title}' starts before the project start date.")
        rationale = milestone.get("rationale")
        if require_schedule or rationale is not None:
            rationale = required_text(rationale, f"Milestone '{title}' timing rationale")
        raw_tasks = milestone.get("tasks")
        if (
            not isinstance(raw_tasks, Sequence)
            or isinstance(raw_tasks, (str, bytes))
            or (not raw_tasks and not allow_empty)
        ):
            raise ValueError(f"Milestone '{title}' needs at least one task.")
        tasks = []
        for task_index, raw_task in enumerate(raw_tasks, 1):
            task = _record(raw_task, f"Task {task_index}")
            task_title = required_text(task.get("title"), f"Task {task_index} title")
            task_due = calendar_day(task.get("due_date"), f"Task '{task_title}' due_date")
            if task_due > due:
                raise ValueError(
                    f"Task '{task_title}' is after its milestone (task {task_due}, milestone ends {due})."
                )
            if phase_start is not None and task_due < phase_start:
                raise ValueError(
                    f"Task '{task_title}' is before its milestone starts (task {task_due}, milestone starts {phase_start})."
                )
            if start is not None and task_due < start:
                raise ValueError(
                    f"Task '{task_title}' is already past due (before the start date)."
                )
            if not reset_status and task.get("status", "not_started") != "not_started":
                raise ValueError(
                    "A task in a new plan must start as not_started; confirm status changes separately."
                )
            item = {"title": task_title, "due_date": task_due.isoformat(), "status": "not_started"}
            estimate = task.get("estimated_minutes")
            if estimate is not None:
                if isinstance(estimate, bool) or not isinstance(estimate, int) or estimate <= 0:
                    raise ValueError("Task estimated_minutes must be a positive integer")
                item["estimated_minutes"] = estimate
            tasks.append(item)
        phase = {"title": title, "due_date": due.isoformat(), "tasks": tasks}
        if phase_start is not None:
            phase["start_date"] = phase_start.isoformat()
        if rationale is not None:
            phase["rationale"] = rationale
        clean.append(phase)
    return clean
