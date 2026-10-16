"""Generate and validate Pawgress project plans with a local Ollama model."""

from __future__ import annotations

import json
from datetime import date
from typing import Any, Protocol

try:
    import ollama
except ImportError:
    ollama = None


class PlanValidationError(ValueError):
    """Raised when a model response cannot safely be saved as a project plan."""


class OllamaClient(Protocol):
    def chat(self, **kwargs: Any) -> Any: ...


PLAN_SCHEMA = {
    "type": "object",
    "properties": {"milestones": {"type": "array", "minItems": 1, "items": {"type": "object", "properties": {"title": {"type": "string"}, "due_date": {"type": "string"}, "tasks": {"type": "array", "minItems": 1, "items": {"type": "object", "properties": {"title": {"type": "string"}, "due_date": {"type": "string"}}, "required": ["title", "due_date"]}}}, "required": ["title", "due_date", "tasks"]}}},
    "required": ["milestones"],
}


def _parse_date(value: Any, field_name: str) -> date:
    if not isinstance(value, str):
        raise PlanValidationError(f"{field_name} must be a YYYY-MM-DD string.")
    try:
        return date.fromisoformat(value)
    except ValueError as exc:
        raise PlanValidationError(f"{field_name} must use YYYY-MM-DD.") from exc


def _required_text(value: Any, field_name: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise PlanValidationError(f"{field_name} must be non-empty text.")
    return value.strip()


def validate_plan(plan: Any, project_deadline: str) -> dict[str, Any]:
    """Return a clean plan or raise PlanValidationError before it reaches db.py."""
    deadline = _parse_date(project_deadline, "Project deadline")
    if not isinstance(plan, dict) or not isinstance(plan.get("milestones"), list):
        raise PlanValidationError("Plan must contain a milestones list.")
    if not plan["milestones"]:
        raise PlanValidationError("Plan must contain at least one milestone.")

    clean_milestones: list[dict[str, Any]] = []
    for milestone_index, milestone in enumerate(plan["milestones"], start=1):
        if not isinstance(milestone, dict):
            raise PlanValidationError(f"Milestone {milestone_index} must be an object.")
        milestone_title = _required_text(milestone.get("title"), f"Milestone {milestone_index} title")
        milestone_date = _parse_date(milestone.get("due_date"), f"Milestone {milestone_index} due_date")
        if milestone_date > deadline:
            raise PlanValidationError(f"Milestone '{milestone_title}' is after the project deadline.")
        tasks = milestone.get("tasks")
        if not isinstance(tasks, list) or not tasks:
            raise PlanValidationError(f"Milestone '{milestone_title}' needs at least one task.")

        clean_tasks: list[dict[str, str]] = []
        for task_index, task in enumerate(tasks, start=1):
            if not isinstance(task, dict):
                raise PlanValidationError(f"Task {task_index} in '{milestone_title}' must be an object.")
            task_title = _required_text(task.get("title"), f"Task {task_index} title")
            task_date = _parse_date(task.get("due_date"), f"Task '{task_title}' due_date")
            if task_date > milestone_date:
                raise PlanValidationError(f"Task '{task_title}' is after its milestone.")
            if task_date > deadline:
                raise PlanValidationError(f"Task '{task_title}' is after the project deadline.")
            clean_tasks.append({"title": task_title, "due_date": task_date.isoformat(), "status": "not_started"})
        clean_milestones.append({"title": milestone_title, "due_date": milestone_date.isoformat(), "tasks": clean_tasks})

    return {"milestones": clean_milestones}


def generate_plan(goal: str, deadline: str, model: str = "qwen3:4b", client: OllamaClient | None = None) -> dict[str, Any]:
    """Ask Ollama for JSON, then validate it before displaying it for user approval."""
    clean_goal = _required_text(goal, "Goal")
    _parse_date(deadline, "Project deadline")
    active_client = client or ollama
    if active_client is None:
        raise RuntimeError("Ollama is not installed. Run: pip install ollama")

    prompt = (
        "Create a practical project plan. Return only JSON matching the supplied schema. "
        "Every date must use YYYY-MM-DD. Each task must be due on or before its milestone, "
        "and all milestones and tasks must be due on or before the project deadline. "
        f"Goal: {clean_goal}\nProject deadline: {deadline}"
    )
    try:
        response = active_client.chat(model=model, messages=[{"role": "user", "content": prompt}], format=PLAN_SCHEMA, options={"temperature": 0})
        content = response["message"]["content"] if isinstance(response, dict) else response.message.content
        parsed = json.loads(content)
    except (KeyError, TypeError, json.JSONDecodeError) as exc:
        raise PlanValidationError("Ollama did not return valid plan JSON.") from exc
    return validate_plan(parsed, deadline)
