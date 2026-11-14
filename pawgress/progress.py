"""Explainable, read-only progress check for the Pawgress midterm demo.

This is a transparent date-and-task rule, not a trained risk prediction.
The local LLM may explain this result through ``agent.py``, but the stored
task states and the rules below determine the status. Focus sessions never
count as completed tasks.

Rules, applied in order:
1. No required tasks -> insufficient_data; all required tasks done -> on_track (complete).
2. Any unfinished task past due, or a passed project deadline -> behind.
3. Any blocked task, or unfinished task/project deadline within the next
   ``risk_window_days`` days -> at_risk.
4. Otherwise -> on_track.

The optional ``as_of`` date makes classroom examples and tests repeatable.
The UI should pass its intended local calendar date explicitly when users are
in a different time zone from the machine running Python. Dates on the due
day are due soon, not overdue. Once all tasks are done, the current snapshot
is reported as on_track with an "all complete" reason; this does not measure
whether those tasks were finished before their deadlines. Skipped tasks remain
saved but are excluded from the required-work denominator; deleted tasks are
excluded from the active snapshot while their history remains stored.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import asdict, dataclass
from datetime import date
from typing import Any

from .schemas import TASK_STATUSES, ProgressStatus
from .validation import calendar_day


@dataclass(frozen=True)
class ProgressResult:
    status: ProgressStatus
    reason: str
    as_of: str
    total_tasks: int
    completed_tasks: int
    skipped_tasks: int
    percent_complete: float
    overdue_task_ids: tuple[int, ...]
    due_soon_task_ids: tuple[int, ...]
    blocked_task_ids: tuple[int, ...]

    def to_dict(self) -> dict[str, Any]:
        """JSON-friendly value for Streamlit or an agent tool result."""
        result = asdict(self)
        for key in ("overdue_task_ids", "due_soon_task_ids", "blocked_task_ids"):
            result[key] = list(result[key])
        return result


def _task_id(task: Mapping[str, Any], position: int) -> int:
    value = task.get("id")
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(f"task {position} must have an integer id")
    return value


def assess_progress(
    project: Mapping[str, Any],
    tasks: Iterable[Mapping[str, Any]],
    *,
    as_of: date | str | None = None,
    risk_window_days: int = 3,
) -> ProgressResult:
    """Return a status and the saved facts that explain it.

    ``project`` and ``tasks`` can come straight from db.get_project() and
    db.list_tasks(). The function does not read or modify the database.
    """
    if (
        isinstance(risk_window_days, bool)
        or not isinstance(risk_window_days, int)
        or risk_window_days < 0
    ):
        raise ValueError("risk_window_days must be a nonnegative integer")
    if not isinstance(project, Mapping):
        raise ValueError("project must be a dictionary")
    today = date.today() if as_of is None else calendar_day(as_of, "as_of")
    project_deadline = calendar_day(project.get("deadline"), "project deadline")

    all_tasks = list(tasks)
    total_saved = len(all_tasks)
    if total_saved == 0:
        return ProgressResult(
            "insufficient_data",
            "No tasks have been saved for this project yet.",
            today.isoformat(),
            0,
            0,
            0,
            0.0,
            (),
            (),
            (),
        )

    required_tasks = 0
    skipped = 0
    completed = 0
    open_tasks: list[tuple[date, int, str, str]] = []
    for position, task in enumerate(all_tasks, start=1):
        if not isinstance(task, Mapping):
            raise ValueError(f"task {position} must be a dictionary")
        task_id = _task_id(task, position)
        title = task.get("title")
        if not isinstance(title, str) or not title.strip():
            raise ValueError(f"task {position} needs a title")
        due = calendar_day(task.get("due_date"), f"task {task_id} due_date")
        status = task.get("status")
        if not isinstance(status, str) or status not in TASK_STATUSES:
            raise ValueError(f"task {task_id} has an unknown status")
        if task.get("skipped"):
            skipped += 1
            continue
        required_tasks += 1
        if status == "done":
            completed += 1
        else:
            open_tasks.append((due, task_id, title.strip(), status))

    common = {
        "as_of": today.isoformat(),
        "total_tasks": required_tasks,
        "completed_tasks": completed,
        "skipped_tasks": skipped,
        "percent_complete": round(completed / required_tasks * 100, 1) if required_tasks else 0.0,
    }
    if required_tasks == 0:
        return ProgressResult(
            status="insufficient_data",
            reason="All saved tasks are marked unnecessary; no required work remains to measure.",
            overdue_task_ids=(),
            due_soon_task_ids=(),
            blocked_task_ids=(),
            **common,
        )
    if not open_tasks:
        return ProgressResult(
            status="on_track",
            reason="All saved tasks are complete.",
            overdue_task_ids=(),
            due_soon_task_ids=(),
            blocked_task_ids=(),
            **common,
        )

    overdue = sorted(
        (item for item in open_tasks if item[0] < today), key=lambda item: (item[0], item[1])
    )
    soon = sorted(
        (item for item in open_tasks if 0 <= (item[0] - today).days <= risk_window_days),
        key=lambda item: (item[0], item[1]),
    )
    blocked = sorted(
        (item for item in open_tasks if item[3] == "blocked"), key=lambda item: (item[0], item[1])
    )
    evidence = {
        "overdue_task_ids": tuple(item[1] for item in overdue),
        "due_soon_task_ids": tuple(item[1] for item in soon),
        "blocked_task_ids": tuple(item[1] for item in blocked),
        **common,
    }

    if overdue:
        due, _task_id_value, title, _status = overdue[0]
        return ProgressResult(
            status="behind",
            reason=f"{len(overdue)} unfinished task(s) are overdue; '{title}' was due {due.isoformat()}.",
            **evidence,
        )
    if project_deadline < today:
        return ProgressResult(
            status="behind",
            reason=f"The project deadline was {project_deadline.isoformat()} and {len(open_tasks)} task(s) remain unfinished.",
            **evidence,
        )
    if blocked:
        return ProgressResult(
            status="at_risk",
            reason=f"{len(blocked)} task(s) are blocked; '{blocked[0][2]}' needs attention.",
            **evidence,
        )
    if soon:
        due, _task_id_value, title, _status = soon[0]
        return ProgressResult(
            status="at_risk",
            reason=f"'{title}' is still unfinished and due {due.isoformat()} (within {risk_window_days} days).",
            **evidence,
        )
    if 0 <= (project_deadline - today).days <= risk_window_days:
        return ProgressResult(
            status="at_risk",
            reason=f"The project deadline is {project_deadline.isoformat()} and {len(open_tasks)} task(s) remain unfinished.",
            **evidence,
        )
    return ProgressResult(
        status="on_track",
        reason=f"No unfinished tasks are overdue, blocked, or due within the next {risk_window_days} days.",
        **evidence,
    )


def check_schedule(
    database: Any, project_id: int, *, as_of: date | str | None = None
) -> dict[str, Any]:
    """Read-only bridge for agent.py; the model must request its invocation."""
    project = database.get_project(project_id)
    if project is None:
        raise KeyError(f"project {project_id} does not exist")
    return assess_progress(project, database.list_tasks(project_id), as_of=as_of).to_dict()
