"""Pawgress's task-first Streamlit application, connected to the team modules."""

from __future__ import annotations

import os
import re
import sqlite3
import time
from base64 import b64encode
from datetime import date, datetime, timedelta
from functools import lru_cache
from html import escape
from pathlib import Path
from uuid import uuid4
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import streamlit as st

from .agent import AgentError, ask_project_agent
from .agent import OllamaClient as AgentClient
from .db import DEFAULT_DB_PATH
from .focus_ui import FocusUIHooks, render_focus_history, render_focus_panel
from .model_client import DEFAULT_HOST, ModelError
from .planner import (
    MILESTONE_LEVELS,
    PlanningClient,
    PlanValidationError,
    generate_plan,
    propose_replan,
    validate_plan,
)
from .task_ui import TaskUIHooks, render_execution_tasks
from .ui_backend import (
    PET_GROWTH_STAGES,
    PET_MAX_LEVELS,
    PET_SHOP,
    Workspace,
    pet_upgrade_cost,
    random_pet_name,
)

ROOT = Path(__file__).resolve().parent.parent
LOGO_PATH = ROOT / "assets" / "logo.png"
APP_VERSION = "2026.11.13.1"
STATUS_LABELS = {
    "not_started": "To do",
    "in_progress": "In progress",
    "blocked": "Blocked",
    "done": "Complete",
}
PROGRESS_LABELS = {
    "on_track": "On track",
    "at_risk": "At risk",
    "behind": "Behind",
    "insufficient_data": "No required tasks",
}
WEEKDAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")


def workspace() -> Workspace:
    return Workspace(os.environ.get("PAWGRESS_DB_PATH", str(DEFAULT_DB_PATH)))


def preferences() -> dict:
    settings = workspace().settings()
    settings["model"] = os.environ.get("PAWGRESS_MODEL") or settings["model"]
    settings["ollama_host"] = os.environ.get("OLLAMA_HOST") or settings.get(
        "ollama_host", DEFAULT_HOST
    )
    settings["timezone"] = os.environ.get("PAWGRESS_TIMEZONE") or settings["timezone"]
    return settings


def local_today() -> date:
    return datetime.now(ZoneInfo(preferences()["timezone"])).date()


def planning_start_day() -> date:
    # Team DB validates against the server day; also respect the user's calendar.
    return max(local_today(), date.today())


def pretty_day(value: str) -> str:
    return date.fromisoformat(value).strftime("%b %d").replace(" 0", " ")


def duration(seconds: int | float) -> str:
    minutes, seconds = divmod(max(0, int(seconds)), 60)
    return f"{minutes:02d}:{seconds:02d}"


@lru_cache(maxsize=6)
def pet_growth_image(pet_type: str, growth_level: int = 0) -> Path:
    pet_type = pet_type if pet_type in {"cat", "dog"} else "dog"
    level = min(2, max(0, int(growth_level)))
    stage = PET_GROWTH_STAGES[level].lower()
    return ROOT / "assets" / f"pet_{pet_type}_{stage}.webp"


def eyebrow(text: str) -> None:
    st.html(f'<div class="pg-eyebrow">{escape(text)}</div>')


@lru_cache(maxsize=32)
def asset(name: str | Path) -> str:
    path = name if isinstance(name, Path) else ROOT / "assets" / name
    if not isinstance(name, Path):
        optimized = path.with_suffix(".webp")
        path = optimized if optimized.exists() else path
    mime = {".webp": "image/webp", ".svg": "image/svg+xml"}.get(path.suffix, "image/png")
    return f"data:{mime};base64," + b64encode(path.read_bytes()).decode("ascii")


def _requested_task_status(message: str, tasks: list[dict]) -> tuple[str, str, list[dict]] | None:
    """Parse explicit task-status requests and match titles only in this project."""
    if not isinstance(message, str) or not message.strip():
        return None
    text = re.sub(r"\s+", " ", message.strip())
    text = text.rstrip(".!?。！？")
    status_pattern = (
        r"in[ -]+progress|not[ -]+started|to[ -]+do|todo|blocked|"
        r"completed|complete|finished|done"
    )
    status_values = {
        "in progress": "in_progress",
        "in-progress": "in_progress",
        "not started": "not_started",
        "not-started": "not_started",
        "to do": "not_started",
        "to-do": "not_started",
        "todo": "not_started",
        "blocked": "blocked",
        "completed": "done",
        "complete": "done",
        "finished": "done",
        "done": "done",
    }
    patterns = (
        re.compile(
            rf"^(?:please\s+)?(?:(?:can|could|would)\s+you\s+)?(?:please\s+)?"
            rf"(?:mark|set|change|update)\s+(?:the\s+)?(?:task\s+)?(?P<title>.+?)"
            rf"\s+(?:(?:as|to)\s+)?(?P<status>{status_pattern})$",
            re.IGNORECASE,
        ),
        re.compile(
            r"^(?:(?:i\s+have|i've|i)\s+)?(?:finished|completed)\s+"
            r"(?:the\s+)?(?:task\s+)?(?P<title>.+)$",
            re.IGNORECASE,
        ),
        re.compile(
            rf"^(?:the\s+)?(?:task\s+)?(?P<title>.+?)\s+(?:is|was)\s+"
            rf"(?P<status>{status_pattern})$",
            re.IGNORECASE,
        ),
    )
    status_phrase = None
    candidate = None
    for index, pattern in enumerate(patterns):
        match = pattern.fullmatch(text)
        if not match:
            continue
        candidate = match.group("title").strip(" \t\n\"'`“”‘’:,-")
        status_phrase = match.groupdict().get("status") or ("done" if index == 1 else None)
        break
    if not candidate or not status_phrase:
        return None
    requested_status = status_values[re.sub(r"\s+", " ", status_phrase.casefold())]

    def normalize(value: str) -> str:
        return " ".join(re.sub(r"[^\w]+", " ", value.casefold()).split())

    key = normalize(candidate)
    matches = [task for task in tasks if key and normalize(task.get("title", "")) == key]
    return candidate, requested_status, matches


def _requested_task_statuses(
    message: str, tasks: list[dict]
) -> list[tuple[str, str, list[dict]]] | None:
    """Parse one or more exact task-status commands, including newline-separated requests."""
    lines = [re.sub(r"^\s*[-*•]\s*", "", line).strip() for line in message.splitlines()]
    lines = [line for line in lines if line]
    if not lines:
        lines = [message.strip()]
    requests = [_requested_task_status(line, tasks) for line in lines]
    if any(request is None for request in requests):
        return None
    if len({request[1] for request in requests}) > 1:
        return None
    return requests


def _completion_chat_reply(
    project_id: int, task_id: int | list[int], earned_before: set[int]
) -> str:
    """Confirm a successfully saved task update using current project records."""
    ws = workspace()
    snapshot = ws.snapshot(project_id)
    summary = ws.completion_summary(project_id)
    companion = ws.companion(project_id)
    task_by_id = {task["id"]: task for task in snapshot["tasks"]}
    task_ids = [task_id] if isinstance(task_id, int) else task_id
    completed_tasks = [task_by_id[item] for item in task_ids]
    completed_names = " and ".join(f"**{task['title']}**" for task in completed_tasks)
    required = summary["required_tasks"]
    percent = round(summary["completed_tasks"] / required * 100) if required else 0
    opening = f"Nice work! I marked {completed_names} complete."
    parts = [
        opening,
        f"Your project is now at **{summary['completed_tasks']}/{required} required tasks** ({percent}%).",
    ]
    new_treats = sum(
        task_id in companion.get("earned_tasks", []) and task_id not in earned_before
        for task_id in task_ids
    )
    if new_treats == 1:
        parts.append(f"{snapshot['pet']['name']} earned 1 treat for this task.")
    elif new_treats > 1:
        parts.append(f"{snapshot['pet']['name']} earned {new_treats} treats for these tasks.")
    if summary["complete"]:
        parts.append("All required tasks are complete—your project celebration is ready.")
        return " ".join(parts)

    pending = [
        task for task in snapshot["tasks"] if task["status"] != "done" and not task.get("skipped")
    ]
    ready = [
        task
        for task in pending
        if task["status"] != "blocked"
        and all(
            task_by_id.get(dependency, {}).get("status") == "done"
            or task_by_id.get(dependency, {}).get("skipped", False)
            for dependency in task.get("depends_on", [])
        )
    ]
    if ready:
        next_task = min(ready, key=lambda item: (item["due_date"], item["id"]))
        milestone = next(
            (item for item in snapshot["milestones"] if item["id"] == next_task["milestone_id"]),
            None,
        )
        location = f" in **{milestone['title']}**" if milestone else ""
        parts.append(
            f"Next ready task: **{next_task['title']}**{location}, due {pretty_day(next_task['due_date'])}."
        )
    elif pending:
        blocked = min(pending, key=lambda item: (item["due_date"], item["id"]))
        unmet = [
            task_by_id[dependency]["title"]
            for dependency in blocked.get("depends_on", [])
            if dependency in task_by_id
            and task_by_id[dependency]["status"] != "done"
            and not task_by_id[dependency].get("skipped")
        ]
        if unmet:
            parts.append(f"Before **{blocked['title']}**, finish **{unmet[0]}**.")
        else:
            parts.append(f"**{blocked['title']}** is currently blocked; review its task details.")
    return " ".join(parts)


def draw_pet(
    state: str,
    companion: dict | None = None,
    room: str = "Inside",
    upgrades: dict | None = None,
) -> None:
    companion = companion or {"stage": 0, "bed": False, "ball": False, "treats": 0}
    upgrades = upgrades or {}
    settings = preferences()
    selected = st.session_state.get("project_picker")
    project_snapshot = workspace().snapshot(selected) if selected else None
    pet = (
        project_snapshot["pet"]
        if project_snapshot
        else {"type": "dog", "name": settings["pet_name"]}
    )
    name = escape(pet["name"], quote=True)
    outside = room == "Outside"
    stage = min(3, companion["stage"])
    growth_level = min(2, max(0, int(companion.get("growth_stage", 0))))
    growth_label = PET_GROWTH_STAGES[growth_level]
    growth_class = f"growth-{growth_label.lower()}"
    house_level = min(3, max(0, int(upgrades.get("house", 0))))
    world = (
        f"world-{stage}.png"
        if outside
        else f"room-level-{house_level}.webp"
        if house_level
        else "room.webp"
    )
    extra = ""
    toy_level = min(3, max(0, int(upgrades.get("toy", 0))))
    if not outside:
        for owned, file, css, alt in (
            (
                toy_level > 0,
                f"pet-ball-level-{toy_level}.webp",
                "pg-ball",
                f"Level {toy_level} redeemed toy ball",
            ),
            (
                state == "feeding",
                "item-treat.png",
                "pg-treat",
                "Treat bowl",
            ),
        ):
            if owned:
                extra += f'<img class="{css}" src="{asset(file)}" alt="{alt}">'
    state_alt = {
        "idle": "waiting for your next step",
        "focusing": "building alongside you",
        "session_finished": "celebrating a saved focus session",
        "feeding": "enjoying a treat",
        "playing": "playing with you",
        "task_complete": "celebrating a completed task",
        "milestone_complete": "celebrating a completed milestone",
    }[state]
    moving = (
        state in {"focusing", "feeding", "playing", "task_complete", "milestone_complete"}
        and not settings["reduced_motion"]
    )
    pet_image = (
        f'<img class="pg-companion pg-{pet["type"]} {growth_class} '
        f'{"building" if state == "focusing" and moving else ""}" '
        f'src="{asset(pet_growth_image(pet["type"], growth_level))}" '
        f'alt="{name}, {growth_label} {pet["type"]}, {state_alt}">'
    )
    decoration_level = min(3, max(0, int(upgrades.get("decoration", 0))))
    room_features = ""
    if not outside and decoration_level:
        toy_names = ("plush bone", "catnip fish", "paw-print yarn ball")
        toy_slots = ("bone", "fish", "yarn")
        toys = "".join(
            f'<span class="pg-pet-toy pg-pet-toy-{toy_slots[index]}" role="img" aria-label="Cartoon {toy_names[index]}"></span>'
            for index in range(len(toy_names))
        )
        room_features = (
            f'<div class="pg-room-feature pg-decor-toys" role="group" '
            f'aria-label="Complete pet toy collection" '
            f"style=\"--pet-toy-sprite: url('{asset('pet-toys-sprite.svg')}')\">{toys}</div>"
        )
    if toy_level > 0:
        extra = extra.replace('class="pg-ball"', f'class="pg-ball pg-toy-level-{toy_level}"')
    room_label = "outdoor play area" if outside else f"room level {house_level}"
    scene = f'''<div class="pg-scene {"outside" if outside else "inside"} pg-pet-{state}" data-pet-state="{state}" data-growth-stage="{growth_label.lower()}" data-room-level="{house_level}" aria-label="{name}, {growth_label} pet in the {room_label}, {state_alt}">
      <img class="pg-world" src="{asset(world)}" alt="{"Home construction stage " + str(stage) if outside else "Your companion’s sunlit room"}">
      {extra}{room_features}{pet_image}
    </div>'''
    if selected and not project_snapshot["project"].get("archived"):
        project_key = escape(str(selected), quote=True)
        scene = (
            f'<a class="pg-pet-chat-link" href="?pet_chat={project_key}#pet-chat-{project_key}" '
            f'target="_top" aria-label="Chat with {name}">{scene}</a>'
        )
    st.html(scene)


def notice(text: str) -> None:
    st.session_state.notice = text


def display_error(error: Exception) -> None:
    st.error(str(error).strip("'"))


def example_draft() -> dict:
    today = local_today()
    milestones = []
    for title, days, tasks in (
        ("Plan the essentials", 5, ["Define the audience and goals", "Plan the pages and content"]),
        ("Create the website", 14, ["Design the key pages", "Build the website"]),
        (
            "Launch with confidence",
            21,
            ["Test the complete experience", "Publish and share the launch"],
        ),
    ):
        due = (today + timedelta(days=days)).isoformat()
        milestones.append(
            {
                "title": title,
                "due_date": due,
                "tasks": [{"title": task, "due_date": due} for task in tasks],
            }
        )
    return {
        "title": "Website launch",
        "goal": "Launch a clear, polished website for my next big idea.",
        "deadline": (today + timedelta(days=21)).isoformat(),
        "plan": {"milestones": milestones},
        "source": "example",
        "pet_type": st.session_state.get("setup_pet_type", "dog"),
        "pet_name": st.session_state.get("setup_pet_name", "Mochi"),
        "token": uuid4().hex,
    }


def milestone_timing(milestone: dict) -> str:
    """Display the length of AI-selected dates; never allocate or change them."""
    end = pretty_day(milestone["due_date"])
    if not milestone.get("start_date"):
        return f"Due {end}"
    start = date.fromisoformat(milestone["start_date"])
    days = (date.fromisoformat(milestone["due_date"]) - start).days + 1
    if days < 1:
        return f"{pretty_day(start.isoformat())} – {end} · check start/end dates"
    return f"{pretty_day(start.isoformat())} – {end} · {days} calendar day(s)"


def suggest_pet_name():
    st.session_state.setup_pet_name = random_pet_name()


def goal_form() -> None:
    with st.container(key="goal_panel"):
        eyebrow("A NEW CHAPTER")
        st.subheader("What are you working toward?")
        st.caption("Start with a goal. Review the plan together before saving anything.")
        st.session_state.setdefault("setup_pet_name", random_pet_name())
        st.selectbox(
            "Choose your companion", ["dog", "cat"], format_func=str.title, key="setup_pet_type"
        )
        st.text_input("Pet name", key="setup_pet_name", max_chars=24)
        st.button("Suggest another name", on_click=suggest_pet_name)
        with st.form("goal_form"):
            title = st.text_input(
                "Project name", placeholder="e.g. Website launch", max_chars=100, key="goal_title"
            )
            goal = st.text_area(
                "Your goal",
                placeholder="What would you like to achieve? Describe the result you want.",
                height=125,
                max_chars=3000,
                key="goal_text",
            )
            milestone_detail = st.selectbox(
                "Milestone detail",
                list(MILESTONE_LEVELS),
                format_func=lambda level: MILESTONE_LEVELS[level]["label"],
                key="goal_milestone_detail",
                help="Choose a broad or detailed breakdown. The AI still decides each milestone and its dates.",
            )
            st.caption(
                "More detail can take longer. “As many as useful” avoids filler and repeated work."
            )
            start = st.date_input(
                "Project start date",
                value=planning_start_day(),
                min_value=planning_start_day(),
                format="YYYY-MM-DD",
                key="goal_start",
            )
            deadline = st.date_input(
                "Target date",
                value=planning_start_day() + timedelta(days=21),
                min_value=planning_start_day(),
                format="YYYY-MM-DD",
                key="goal_deadline",
            )
            submitted = st.form_submit_button(
                "Generate plan", type="primary", icon=":material/auto_awesome:"
            )
        st.caption(
            "The AI chooses the milestone count and time allocation from your goal and project period. Your draft is saved only after approval."
        )
        if submitted:
            if not goal.strip():
                st.error("Add a goal so Pawgress knows what you want to achieve.")
            else:
                settings = preferences()
                try:
                    with st.status("Preparing your local model…", expanded=False) as progress:
                        last_update = [0.0]

                        def report(event):
                            now = time.monotonic()
                            elapsed = event.get("elapsed_seconds", 0)
                            if elapsed and now - last_update[0] < 0.4:
                                return
                            last_update[0] = now
                            label = {
                                "loading": "Loading your model…",
                                "generating": "Creating your plan…",
                                "repairing": "Correcting the plan…",
                            }[event["stage"]]
                            progress.update(
                                label=label + (f" {elapsed:.0f}s" if elapsed else ""),
                                state="running",
                            )

                        plan = generate_plan(
                            goal.strip(),
                            deadline.isoformat(),
                            model=settings["model"],
                            client=PlanningClient(host=settings["ollama_host"], timeout=180),
                            start_date=start.isoformat(),
                            on_progress=report,
                            milestone_detail=milestone_detail,
                        )
                        progress.update(label="Plan ready to review", state="complete")
                    st.session_state.draft = {
                        "title": title.strip() or goal.strip()[:70],
                        "goal": goal.strip(),
                        "deadline": deadline.isoformat(),
                        "start_date": start.isoformat(),
                        "plan": plan,
                        "source": "ai",
                        "milestone_detail": milestone_detail,
                        "constraints": plan.get("applied_constraints", {}),
                        "token": uuid4().hex,
                        "pet_type": st.session_state.setup_pet_type,
                        "pet_name": st.session_state.setup_pet_name.strip() or random_pet_name(),
                    }
                    st.rerun()
                except (ConnectionError, OSError):
                    st.error(
                        "Pawgress couldn’t reach the local model. Start Ollama and check the connection in Settings. Your goal is still here."
                    )
                except (PlanValidationError, ModelError) as error:
                    display_error(error)
        st.divider()
        if st.button(
            "Explore with an example",
            icon=":material/wand_stars:",
            help="A clearly labelled example plan. No model call or database write until you save.",
        ):
            st.session_state.draft = example_draft()
            st.rerun()


def review_plan() -> None:
    draft = st.session_state.draft
    token = draft["token"]
    with st.container(key="plan_review"):
        eyebrow("YOUR PLAN, READY TO REFINE")
        st.subheader("A clear path to your goal")
        if draft["source"] == "example":
            st.info("Example plan · provided for exploration, not generated by AI.")
        else:
            st.caption("Generated by your local model. Check the steps and dates before saving.")
        st.write(draft["goal"])
        if draft["source"] == "ai":
            level = draft.get("milestone_detail", "auto")
            st.caption(
                f"Milestone detail: {MILESTONE_LEVELS[level]['label']} · {len(draft['plan']['milestones'])} generated"
            )
            st.caption(
                f"Planned completion: {pretty_day(draft['plan']['planned_completion_date'])} · Final deadline: {pretty_day(draft['deadline'])}"
            )
            st.caption(
                "Effort and cost figures below are AI estimates, not recorded actuals or quotes."
            )
            constraints = draft.get("constraints", {})
            constraint_labels = []
            if constraints.get("unavailable_dates"):
                constraint_labels.append(
                    "Unavailable: " + ", ".join(constraints["unavailable_dates"])
                )
            if constraints.get("available_weekdays") != list(range(7)):
                constraint_labels.append(
                    "Available weekdays: "
                    + ", ".join(WEEKDAYS[day] for day in constraints.get("available_weekdays", []))
                )
            if constraints.get("daily_capacity_minutes"):
                constraint_labels.append(
                    f"Daily limit: {constraints['daily_capacity_minutes'] / 60:g} h"
                )
            if constraints.get("budget_amount") is not None:
                constraint_labels.append(
                    f"Budget limit: {constraints['budget_amount']} {constraints.get('budget_currency', 'USD')}"
                )
            if constraint_labels:
                st.caption("Validated constraints · " + " · ".join(constraint_labels))
        with st.form(f"review_{token}"):
            title = st.text_input("Project name", value=draft["title"], max_chars=100)
            project_start = None
            if draft.get("start_date"):
                project_start = st.date_input(
                    "Project start date",
                    value=date.fromisoformat(draft["start_date"]),
                    min_value=planning_start_day(),
                    format="YYYY-MM-DD",
                    key=f"project_start_{token}",
                )
            deadline = st.date_input(
                "Project deadline",
                value=date.fromisoformat(draft["deadline"]),
                min_value=local_today(),
                format="YYYY-MM-DD",
            )
            milestones = []
            for index, milestone in enumerate(draft["plan"]["milestones"]):
                with st.expander(f"{index + 1:02d} · {milestone['title']}", expanded=True):
                    m_title = st.text_input(
                        f"Milestone {index + 1} title",
                        milestone["title"],
                        key=f"m_title_{token}_{index}",
                        max_chars=150,
                    )
                    phase_start = None
                    rationale = None
                    if milestone.get("start_date"):
                        phase_start = st.date_input(
                            f"Milestone {index + 1} start",
                            value=date.fromisoformat(milestone["start_date"]),
                            format="YYYY-MM-DD",
                            key=f"m_start_{token}_{index}",
                        )
                    due = st.date_input(
                        f"Milestone {index + 1} target",
                        value=date.fromisoformat(milestone["due_date"]),
                        format="YYYY-MM-DD",
                        key=f"m_due_{token}_{index}",
                    )
                    if phase_start is not None:
                        st.caption(
                            milestone_timing(
                                {"start_date": phase_start.isoformat(), "due_date": due.isoformat()}
                            )
                        )
                    if milestone.get("rationale"):
                        rationale = st.text_area(
                            f"Why this time allocation · milestone {index + 1}",
                            value=milestone["rationale"],
                            key=f"m_rationale_{token}_{index}",
                        )
                    tasks = st.data_editor(
                        [
                            {
                                "task_key": str(task_index),
                                "title": t["title"],
                                "due_date": date.fromisoformat(t["due_date"]),
                            }
                            for task_index, t in enumerate(milestone["tasks"])
                        ],
                        key=f"review_tasks_{token}_{index}",
                        hide_index=True,
                        num_rows="dynamic",
                        width="stretch",
                        column_config={
                            "task_key": None,
                            "title": st.column_config.TextColumn(
                                "Task", required=True, max_chars=200
                            ),
                            "due_date": st.column_config.DateColumn(
                                "Target date", required=True, format="YYYY-MM-DD"
                            ),
                        },
                    )
                    clean_tasks = []
                    for task in tasks:
                        task_date = task.get("due_date")
                        if isinstance(task_date, datetime):
                            task_date = task_date.date()
                        clean_task = {
                            "title": task.get("title"),
                            "due_date": task_date.isoformat()
                            if isinstance(task_date, date)
                            else task_date,
                        }
                        task_key = task.get("task_key")
                        if task_key is not None and str(task_key).isdigit():
                            original = milestone["tasks"][int(task_key)]
                            original_due = date.fromisoformat(original["due_date"])
                            revised_due = (
                                date.fromisoformat(clean_task["due_date"])
                                if isinstance(clean_task["due_date"], str)
                                else clean_task["due_date"]
                            )
                            day_shift = (revised_due - original_due).days
                            clean_task.update(
                                {
                                    key: original[key]
                                    for key in (
                                        "duration_days",
                                        "depends_on",
                                        "estimated_minutes",
                                        "estimated_cost",
                                        "daily_work",
                                    )
                                    if key in original
                                }
                            )
                            if day_shift and clean_task.get("daily_work"):
                                clean_task["daily_work"] = [
                                    {
                                        **entry,
                                        "date": (
                                            date.fromisoformat(entry["date"])
                                            + timedelta(days=day_shift)
                                        ).isoformat(),
                                    }
                                    for entry in clean_task["daily_work"]
                                ]
                        clean_tasks.append(clean_task)
                    renamed = {
                        original["title"]: clean["title"]
                        for original, clean in zip(milestone["tasks"], clean_tasks)
                        if original["title"] != clean["title"]
                    }
                    for task in clean_tasks:
                        task["depends_on"] = [
                            renamed.get(value, value) for value in task.get("depends_on", [])
                        ]
                    st.caption(
                        " · ".join(
                            f"{task['title']}: ~{task.get('estimated_minutes', 0) / 60:g} h"
                            + (
                                f", estimated {task.get('estimated_cost'):.2f} {draft.get('constraints', {}).get('budget_currency', 'USD')}"
                                if task.get("estimated_cost") is not None
                                else ""
                            )
                            for task in clean_tasks
                            if task.get("estimated_minutes") is not None
                        )
                    )
                    phase = {"title": m_title, "due_date": due.isoformat(), "tasks": clean_tasks}
                    if phase_start is not None:
                        phase["start_date"] = phase_start.isoformat()
                    if rationale is not None:
                        phase["rationale"] = rationale
                    milestones.append(phase)
            st.caption(
                f"Use dates on or after {pretty_day((project_start or planning_start_day()).isoformat())}. Tasks must fit their milestone and project deadline. New tasks start as To do."
            )
            approved = st.checkbox("I’ve reviewed the tasks, milestones and dates.")
            saved = st.form_submit_button("Save plan", type="primary", icon=":material/check:")
        if saved:
            if not approved:
                st.warning("Review the plan and check the confirmation before saving.")
            elif not title.strip():
                st.warning("Give your project a name.")
            else:
                try:
                    earliest = max(
                        project_start or planning_start_day(), planning_start_day()
                    ).isoformat()
                    clean = validate_plan(
                        {"milestones": milestones},
                        deadline.isoformat(),
                        start_date=earliest,
                        constraints=draft.get("constraints"),
                        require_estimates=draft["source"] == "ai",
                    )
                    project_id = workspace().save_plan(
                        draft["goal"],
                        deadline,
                        clean,
                        title=title,
                        draft_token=token,
                        source=draft["source"],
                        start_date=project_start,
                        milestone_detail=draft.get("milestone_detail", "auto"),
                        pet_type=draft.get("pet_type", "dog"),
                        pet_name=draft.get("pet_name"),
                    )
                    workspace().snapshot(project_id)
                    st.session_state.pending_project = project_id
                    st.session_state.route = "project"
                    st.session_state.pending_nav = "Overview"
                    st.session_state.pop("draft", None)
                    notice("Your plan is saved. Let’s take the first small step.")
                    st.rerun()
                except (ValueError, KeyError, sqlite3.Error) as error:
                    display_error(error)
        if st.button("Discard draft", icon=":material/close:"):
            st.session_state.pop("draft", None)
            st.rerun()


def manage_project(snapshot: dict, *, expanded=False) -> None:
    project = snapshot["project"]
    project_id = project["id"]
    with st.expander("Project details and actions", expanded=expanded):
        st.markdown("**Edit existing project**")
        st.caption(
            "Change the project name, goal, milestone labels, or task names here. Deadline and schedule changes use the separate adjustment choices below."
        )
        with st.form(f"project_details_{project_id}"):
            title = st.text_input(
                "Project name",
                value=project["display_name"],
                key=f"edit_title_{project_id}",
                max_chars=100,
            )
            goal = st.text_area(
                "Project goal", value=project["goal"], key=f"edit_goal_{project_id}", max_chars=3000
            )
            milestone_changes, task_changes = {}, {}
            with st.expander("Edit milestones and tasks"):
                for phase in snapshot["milestones"]:
                    st.markdown(f"**{escape(phase['title'])}**")
                    phase_title = st.text_input(
                        "Milestone title",
                        value=phase["title"],
                        key=f"edit_phase_title_{project_id}_{phase['id']}",
                    )
                    rationale = st.text_input(
                        "Timing reason",
                        value=phase.get("rationale") or "",
                        key=f"edit_phase_reason_{project_id}_{phase['id']}",
                    )
                    milestone_changes[phase["id"]] = {
                        "title": phase_title,
                        "rationale": rationale.strip() or None,
                    }
                    for task in snapshot["tasks"]:
                        if task["milestone_id"] == phase["id"]:
                            task_title = st.text_input(
                                "Task title",
                                value=task["title"],
                                key=f"edit_task_title_{project_id}_{task['id']}",
                            )
                            task_changes[task["id"]] = {"title": task_title}
            save = st.form_submit_button("Save project details", type="primary")
        if save:
            try:
                workspace().update_project(
                    project_id,
                    title=title,
                    goal=goal,
                    milestone_changes=milestone_changes,
                    task_changes=task_changes,
                )
                notice("Project details saved. Deadline changes are handled separately below.")
                st.rerun()
            except (ValueError, KeyError, sqlite3.Error) as error:
                display_error(error)
        st.divider()
        st.markdown("**Delete project**")
        confirm = st.checkbox(
            "Delete this project, its tasks, chat, rewards and focus records permanently.",
            key=f"confirm_delete_{project_id}",
        )
        if st.button("Delete project", key=f"delete_project_{project_id}", disabled=not confirm):
            try:
                workspace().delete_project(project_id)
                st.session_state.route = "home"
                for key in list(st.session_state):
                    if key.startswith(
                        (
                            "edit_",
                            "confirm_delete_",
                            "task_status_",
                            "task_loaded_",
                            "task_filter_",
                            "focus_task_",
                            "chat_error_",
                        )
                    ):
                        st.session_state.pop(key, None)
                st.session_state.pop("finished_session_id", None)
                st.session_state.pending_project = None
                notice("Project deleted.")
                st.rerun()
            except (ValueError, KeyError, sqlite3.Error) as error:
                display_error(error)


def toggle_focus(project_id):
    active = workspace().active_focus()
    if active and active["project_id"] == project_id:
        workspace().pause_focus(active["token"], resume=bool(active.get("paused")))


def end_focus(project_id):
    active = workspace().active_focus()
    if not active or active["project_id"] != project_id:
        return
    session = workspace().finish_focus(active["token"])
    st.session_state.finished_focus = {
        "project_id": project_id,
        "task_id": active["task_id"],
        "seconds": session["duration_seconds"],
    }
    pet = workspace().snapshot(project_id)["pet"]
    st.session_state[f"pet_event_{project_id}"] = {
        "kind": "session_finished",
        "until": time.time() + 18,
        "message": f"{pet['name']} celebrates your saved {duration(session['duration_seconds'])} focus session!",
    }


def maybe_celebrate_completion(project_id, was_complete):
    ws = workspace()
    if (
        not was_complete
        and ws.completion_summary(project_id)["complete"]
        and ws.claim_completion_celebration(project_id)
    ):
        st.session_state.route = "celebrate"


def start_focus(project_id):
    selected = st.session_state.get(f"focus_task_{project_id}")
    if selected is None:
        return
    try:
        snapshot = workspace().snapshot(project_id)
        available = {
            task["id"]
            for task in snapshot["tasks"]
            if task["status"] != "done" and not task.get("skipped")
        }
        if selected not in available:
            raise ValueError("Choose an unfinished task before starting focus.")
        workspace().start_focus(project_id, selected)
        st.session_state.pop("focus_start_error", None)
    except (ValueError, KeyError, sqlite3.Error) as error:
        st.session_state.focus_start_error = str(error)


def save_focus_result(project_id):
    finished = st.session_state.get("finished_focus")
    if not finished or finished["project_id"] != project_id:
        return
    status = st.session_state.get("focus_finish_choice", "Leave unchanged")
    try:
        if status != "Leave unchanged":
            task_status = "done" if status == "Completed" else "in_progress"
            was_complete = workspace().completion_summary(project_id)["complete"]
            before = workspace().companion(project_id)
            workspace().update_task(
                project_id,
                finished["task_id"],
                task_status,
            )
            st.session_state[f"task_status_{project_id}_{finished['task_id']}"] = task_status
            st.session_state[f"task_done_{project_id}_{finished['task_id']}"] = (
                task_status == "done"
            )
            after = workspace().companion(project_id)
            maybe_celebrate_completion(project_id, was_complete)
            if status == "Completed" and len(after["earned_tasks"]) > len(before["earned_tasks"]):
                pet = workspace().snapshot(project_id)["pet"]
                milestone = len(after["earned_milestones"]) > len(before["earned_milestones"])
                st.session_state[f"pet_event_{project_id}"] = {
                    "kind": "milestone_complete" if milestone else "task_complete",
                    "until": time.time() + 18,
                    "message": f"{pet['name']} celebrates a finished milestone!"
                    if milestone
                    else f"{pet['name']} celebrates your completed task and earns a treat!",
                }
    except (ValueError, KeyError, sqlite3.Error) as error:
        st.session_state.focus_result_error = str(error)
        return
    st.session_state.pop("finished_focus", None)
    st.session_state.pop("focus_finish_choice", None)
    st.session_state.pop("focus_result_error", None)


def saved_timeline(snapshot: dict, assessment: dict) -> None:
    with st.container(key="timeline_panel"):
        eyebrow("THE PATH AHEAD")
        st.subheader("Saved timeline")
        st.caption(assessment["reason"])
        for milestone in snapshot["milestones"]:
            tasks = [
                t
                for t in snapshot["tasks"]
                if t["milestone_id"] == milestone["id"] and not t.get("skipped")
            ]
            completed = sum(t["status"] == "done" for t in tasks)
            st.markdown(f"**{escape(milestone['title'])}**")
            st.caption(
                f"{milestone_timing(milestone)} · {completed}/{len(tasks)} required tasks complete"
            )
            if milestone.get("rationale"):
                st.caption(milestone["rationale"])
            st.progress(completed / len(tasks) if tasks else 0)
            with st.expander(f"View steps · {milestone['title']}"):
                for task in tasks:
                    st.write(f"{STATUS_LABELS[task['status']]} · {task['title']}")
                    st.caption(pretty_day(task["due_date"]))


def settings_page() -> None:
    prefs = preferences()
    with st.container(key="goal_panel"):
        eyebrow("YOUR WORKSPACE, YOUR PACE")
        st.subheader("Workspace preferences")
        with st.form("preferences"):
            name = prefs["pet_name"]
            tone = st.selectbox(
                "Response style",
                ["supportive", "direct"],
                index=["supportive", "direct"].index(prefs["companion_tone"]),
                format_func=lambda x: {
                    "supportive": "Warm & encouraging",
                    "direct": "Clear & direct",
                }[x],
            )
            minutes = st.number_input(
                "Focus target (minutes)",
                min_value=1,
                max_value=180,
                value=prefs["focus_minutes"],
                disabled=workspace().active_focus() is not None,
            )
            motion = st.checkbox("Reduce motion", value=prefs["reduced_motion"])
            zone = st.text_input(
                "Your time zone",
                prefs["timezone"],
                help="IANA time zone, for example America/Los_Angeles, Asia/Shanghai or UTC.",
            )
            st.caption("Your time zone controls daily progress checks and displayed session times.")
            with st.expander("Local model connection"):
                host = st.text_input("Ollama address", prefs["ollama_host"])
                model = st.text_input("Model name", prefs["model"])
                st.caption(
                    "The model runs on the computer at this address. Use 127.0.0.1 for local-only planning."
                )
            save = st.form_submit_button("Save preferences", type="primary")
        if save:
            try:
                workspace().save_settings(
                    {
                        "pet_name": name.strip(),
                        "companion_tone": tone,
                        "focus_minutes": int(minutes),
                        "reduced_motion": motion,
                        "timezone": zone,
                        "model": model.strip(),
                        "ollama_host": host.rstrip("/"),
                    }
                )
                notice("Your preferences are saved.")
                st.rerun()
            except (ValueError, ZoneInfoNotFoundError, sqlite3.Error) as error:
                display_error(error)
        if st.button("Check model connection", icon=":material/lan:"):
            try:
                models = (
                    AgentClient(host=prefs["ollama_host"], timeout=4)
                    .request("/api/tags")
                    .get("models", [])
                )
                names = [item["name"] for item in models]
                if prefs["model"] in names:
                    st.success(f"Connected. {prefs['model']} is available.")
                else:
                    st.warning(
                        f"Ollama is connected. Download your model first: ollama pull {prefs['model']}"
                    )
            except (ModelError, ValueError):
                st.error("Cannot reach Ollama. Start Ollama and check the address above.")
        if st.button(
            "Load model now", help="Prepare the installed model before generating a plan."
        ):
            try:
                with st.spinner("Loading the selected local model…", show_time=True):
                    AgentClient(host=prefs["ollama_host"], timeout=180).warm_up(prefs["model"])
                st.success("Model ready. You can generate your plan now.")
            except ModelError as error:
                display_error(error)
        st.caption("Choose a dog or cat companion; both share the same rewards and reactions.")
        st.caption(
            f"Pawgress version {APP_VERSION} · final-answer chat and existing-project editor"
        )


def chat_panel(project_id: int | None, read_only=False) -> None:
    ws = workspace()
    pet = ws.snapshot(project_id)["pet"] if project_id else None
    companion = ws.companion(project_id) if project_id else {}
    start_pet_chat = project_id is not None and st.query_params.get("pet_chat") == str(project_id)
    if start_pet_chat:
        del st.query_params["pet_chat"]
    with st.container(key="chat_panel"):
        if project_id:
            st.html(f'<div id="pet-chat-{project_id}"></div>')
            with st.container(key="chat_pet_scene"):
                growth_level = min(2, max(0, int(companion.get("growth_stage", 0))))
                growth_label = PET_GROWTH_STAGES[growth_level]
                st.html(
                    f'<div class="pg-chat-pet-card" data-growth-stage="{growth_label.lower()}" '
                    f'aria-label="{escape(pet["name"])} at the {growth_label} growth stage">'
                    f'<img src="{asset(pet_growth_image(pet["type"], growth_level))}" '
                    f'alt="{escape(pet["name"])}, {growth_label} companion">'
                    f'<div class="pg-chat-pet-name">{escape(pet["name"])} '
                    f"<span>· {growth_label}</span></div>"
                    "</div>"
                )
        eyebrow("YOUR PET COMPANION" if pet else "YOUR PROJECT AGENT")
        st.subheader(f"Chat with {pet['name']}" if pet else "Plan with Pawgress")
        st.caption(
            "Ask about your progress, priorities, or task steps. I use this project's latest "
            "saved details. To update a task, say “Mark [exact task name] as in progress” "
            "or name one of its four statuses."
        )
        history = ws.chat_history(project_id) if project_id else []
        last_reply = history[-1] if history else {}
        if project_id:
            if (
                last_reply.get("role") == "assistant"
                and isinstance(last_reply.get("activity"), dict)
                and last_reply["activity"].get("truncated")
            ):
                if st.button("Continue reply", key=f"continue_reply_{project_id}"):
                    prompt = "Please continue your previous answer briefly, without repeating what you already said."
                    st.session_state[f"pending_chat_prompt_{project_id}"] = prompt
            a, b, c = st.columns(3, gap="small")
            for column, label, question in (
                (a, "Progress", "Am I on track?"),
                (
                    b,
                    "Deadline soon",
                    "My deadline is getting close. What should I focus on first?",
                ),
                (c, "Task steps", "How should I work through my next unfinished task?"),
            ):
                if column.button(label, key=f"chat_{label}_{project_id}", width="stretch"):
                    st.session_state[f"pending_chat_prompt_{project_id}"] = question
        conversation = st.container(height=260, border=False, key="chat_history", autoscroll=True)
        with conversation:
            if not history and not start_pet_chat:
                with st.chat_message("assistant"):
                    if pet:
                        st.caption(pet["name"])
                    st.write(
                        f"Hi, I’m {pet['name']}! Tell me what’s on your mind—‘I’m stuck’, "
                        "‘I only have 20 minutes’, or ask about your project. English and 中文 are welcome."
                        if pet
                        else "Start with a goal and save your plan. Then we can check your real progress together."
                    )
            previous = None
            for message in history:
                if (
                    message["role"] == "user"
                    and previous
                    and previous["role"] == "user"
                    and previous["content"] == message["content"]
                ):
                    continue
                previous = message
                with st.chat_message(message["role"]):
                    if message["role"] == "assistant" and pet:
                        st.caption(pet["name"])
                    st.markdown(message["content"])
                    if message.get("activity"):
                        if isinstance(message["activity"], dict) and message["activity"].get(
                            "truncated"
                        ):
                            st.caption(
                                "Partial answer · the model reached its output limit. Continue below if you need the rest."
                            )
        if start_pet_chat:
            with st.chat_message("assistant"):
                st.caption(pet["name"])
                st.write(f"Hi, I’m {pet['name']}. What shall we work on together?")
        if read_only:
            st.caption("Archived project · saved conversation is read-only.")
            return
        prompt = st.session_state.pop(f"pending_chat_prompt_{project_id}", None)
        retry = False
        with st.form(f"pet_chat_form_{project_id}", clear_on_submit=True, border=False):
            typed = st.text_area(
                "Message your pet",
                placeholder="Ask anything about your project or a task…",
                key=f"chat_input_{project_id}",
                disabled=project_id is None,
                max_chars=2000,
                height=68,
                label_visibility="collapsed",
            )
            submitted = st.form_submit_button(
                f"Send to {pet['name']}" if pet else "Send",
                type="primary",
                disabled=project_id is None,
                width="stretch",
                on_click=_handle_chat_status_submit if project_id else None,
                args=(project_id,) if project_id else (),
            )
        status_handled = bool(
            project_id and st.session_state.pop(f"chat_status_handled_{project_id}", False)
        )
        prompt = None if status_handled else (typed if submitted and typed.strip() else prompt)
        last_error = st.session_state.get(f"chat_error_{project_id}")
        if last_error:
            st.warning(last_error["message"])
            if st.button("Retry last message", key=f"retry_{project_id}"):
                prompt, retry = last_error["prompt"], True
        if prompt and project_id:
            if history and history[-1]["role"] == "user" and history[-1]["content"] == prompt:
                retry = True
            if not retry:
                ws.append_chat(project_id, "user", prompt)
            try:
                prefs = preferences()
                style = (
                    "Be concise and direct."
                    if prefs["companion_tone"] == "direct"
                    else "Use a warm, encouraging tone while staying brief and using bullet points."
                )
                if pet:
                    style = (
                        f"You are {pet['name']}, the user's {pet['type']} pet companion in Pawgress. "
                        "Speak as the pet in a warm first-person voice, while giving concise, accurate "
                        "project help grounded in saved records. Never claim to change saved work. "
                        + style
                    )
                with conversation:
                    if not retry:
                        with st.chat_message("user"):
                            st.markdown(prompt)
                    with st.chat_message("assistant"):
                        if pet:
                            st.caption(pet["name"])
                        live_reply = st.empty()
                reply_parts = []
                last_render = [0.0]

                def show_token(text):
                    reply_parts.append(text)
                    now = time.monotonic()
                    if now - last_render[0] >= 0.08:
                        live_reply.markdown("".join(reply_parts) + " ▌")
                        last_render[0] = now

                with st.spinner("Preparing your answer…", show_time=True):
                    result = ask_project_agent(
                        str(project_id),
                        prompt,
                        schedule_reader=lambda value: ws.schedule_reader(
                            value, as_of=local_today()
                        ),
                        client=AgentClient(host=prefs["ollama_host"], timeout=180),
                        model=prefs["model"],
                        fast_context=True,
                        on_token=show_token,
                        history=history[:-1]
                        if retry and history and history[-1]["role"] == "user"
                        else history,
                        response_preference=style,
                    )
                ws.append_chat(
                    project_id,
                    "assistant",
                    result["answer"],
                    activity={
                        "events": result["activity"],
                        "model": result["model"],
                        "elapsed_seconds": result["elapsed_seconds"],
                        "first_token_seconds": result.get("first_token_seconds"),
                        "first_model_text_seconds": result.get("first_model_text_seconds"),
                        "model_requests": result.get("model_requests"),
                        "metrics": result.get("metrics", {}),
                        "truncated": result.get("truncated", False),
                        "attempt_metrics": result.get("attempt_metrics", []),
                    },
                )
                st.session_state.pop(f"chat_error_{project_id}", None)
                st.rerun()
            except AgentError as error:
                st.session_state[f"chat_error_{project_id}"] = {
                    "prompt": prompt,
                    "message": str(error),
                }
                st.rerun()


def go_project(project_id):
    st.session_state.pending_project = project_id
    st.session_state.pending_nav = "Overview"
    st.session_state.route = "project"
    st.rerun()


def restore_location(projects, ws):
    """Restore the last route and selected project from the browser URL once per session."""
    if st.session_state.get("_location_initialized"):
        return
    routes = {"home", "active", "archived", "create", "project", "celebrate"}
    route = st.query_params.get("route", "home")
    if route not in routes:
        route = "home"
    raw_project = st.query_params.get("project")
    project_ids = {item["id"] for item in projects}
    try:
        project_id = int(raw_project) if raw_project else None
    except (TypeError, ValueError):
        project_id = None
    if project_id not in project_ids:
        project_id = None
    if project_id is not None:
        st.session_state.project_picker = project_id
        pet = ws.snapshot(project_id)["pet"]
        options = ["Overview", "Timeline & Focus", f"{pet['name']}'s House", "Project Settings"]
        section = st.query_params.get("section", "Overview")
        st.session_state.navigation = section if section in options else "Overview"
    elif route in {"project", "celebrate"}:
        route = "home"
    st.session_state.route = route
    st.session_state._location_initialized = True


def persist_location(selected):
    """Keep browser refreshes on the current route, project, and project section."""
    route = st.session_state.get("route", "home")
    if selected is None and route in {"project", "celebrate"}:
        route = "home"
        st.session_state.route = route
    st.query_params["route"] = route
    if selected is None:
        st.query_params.pop("project", None)
        st.query_params.pop("section", None)
        return
    st.query_params["project"] = str(selected)
    st.query_params["section"] = st.session_state.get("navigation", "Overview")


def home_page():
    st.title("Welcome to Pawgress")
    st.write("Create an AI plan, make progress, and build a home with your companion.")
    with st.container(key="welcome_panel"):
        guide, companions = st.columns([1.65, 1], gap="large", vertical_alignment="center")
        with guide:
            eyebrow("A little note from Pawgress")
            st.subheader("Your project, one paw-step at a time")
            st.markdown(
                "1. Create a project and choose a dog or cat.\n"
                "2. Review the AI plan and save it.\n"
                "3. Use **Timeline & Focus** to work and update tasks.\n"
                "4. Spend earned treats in your pet’s house.\n"
                "5. Edit your plan in **Project Settings**.\n"
                "6. Celebrate your finish, then archive the project."
            )
            st.caption(
                "Your AI can suggest schedules and explain saved records. It never silently edits your project."
            )
        with companions:
            dog, cat = st.columns(2, gap="small")
            dog.image(str(pet_growth_image("dog", 2)), caption="Grown dog buddy", width="stretch")
            cat.image(
                str(pet_growth_image("cat", 2)),
                caption="Grown cat buddy",
                width="stretch",
            )
            st.caption("Choose your companion when you start a project.")
    columns = st.columns(3)
    for col, label, route in zip(
        columns,
        ["New project", "Open active projects", "View archived projects"],
        ["create", "active", "archived"],
    ):
        if col.button(label, width="stretch"):
            st.session_state.route = route
            if route == "create":
                st.session_state.setup_pet_name = random_pet_name()
                st.session_state.setup_pet_type = "dog"
            st.rerun()


def project_list(archived=False):
    st.title("Archived projects" if archived else "Your active projects")
    st.caption(
        "Archived projects are read-only." if archived else "Open a project to continue your work."
    )
    projects = [p for p in workspace().list_projects() if p["archived"] == archived]
    if not projects:
        st.info("No projects here yet.")
        return
    columns = st.columns(2, gap="medium")
    for index, project in enumerate(projects):
        with columns[index % len(columns)]:
            with st.container(key=f"project_card_{project['id']}"):
                st.subheader(project["display_name"])
                eyebrow("READ-ONLY ARCHIVE" if archived else "ACTIVE PROJECT")
                st.caption(f"Final deadline · {project['deadline']}")
                if st.button("Open", key=f"open_{project['id']}", width="stretch"):
                    go_project(project["id"])


def overview_page(snapshot, assessment):
    project = snapshot["project"]
    pet = snapshot["pet"]
    reward = workspace().companion(project["id"])
    growth_level = min(2, max(0, int(reward.get("growth_stage", 0))))
    st.title(project["display_name"])
    st.caption(
        f"Today: {local_today().isoformat()} · Deadline: {project['deadline']} · "
        f"{pet['name']} the {pet['type']} · {PET_GROWTH_STAGES[growth_level]}"
    )
    st.write(project["goal"])
    a, b, c = st.columns(3)
    a.metric("Project completion", f"{assessment['percent_complete']}%")
    b.metric(
        "Required tasks complete", f"{assessment['completed_tasks']}/{assessment['total_tasks']}"
    )
    b.caption(
        f"Each required task counts equally. {assessment['skipped_tasks']} unnecessary task(s) excluded; deleted tasks no longer count."
    )
    summary = workspace().completion_summary(project["id"])
    c.metric("Milestones complete", f"{summary['milestones']}/{summary['required_milestones']}")
    c.caption(
        f"{summary['milestones'] / summary['required_milestones']:.0%} of required milestones"
        if summary["required_milestones"]
        else "No required milestones"
    )
    st.progress(assessment["percent_complete"] / 100)
    st.write(f"**{PROGRESS_LABELS[assessment['status']]}** — {assessment['reason']}")
    st.caption(
        "On track: no overdue, blocked, or soon-due required tasks. At risk: a required task is blocked or due within 3 days, or the project deadline is within 3 days. Behind: a required task or project deadline has passed."
    )
    phases = sorted(
        snapshot["milestones"], key=lambda m: (m.get("start_date") or m["due_date"], m["id"])
    )
    current = next(
        (
            m
            for m in phases
            if (
                required := [
                    t
                    for t in snapshot["tasks"]
                    if t["milestone_id"] == m["id"] and not t.get("skipped")
                ]
            )
            and any(t["status"] != "done" for t in required)
        ),
        None,
    )
    st.subheader("Current milestone")
    if current:
        owned = [t for t in snapshot["tasks"] if t["milestone_id"] == current["id"]]
        required = [t for t in owned if not t.get("skipped")]
        ratio = sum(t["status"] == "done" for t in required) / len(required) if required else 0
        st.write(f"{current['title']} · {ratio:.0%} complete")
        st.progress(ratio)
        st.caption("Earliest unfinished milestone in the saved schedule.")
    else:
        st.write(
            "All required milestones complete."
            if summary["required_milestones"]
            else "No required milestone work remains."
        )
    st.subheader("Upcoming and overdue tasks")
    pending = sorted(
        [t for t in snapshot["tasks"] if t["status"] != "done" and not t.get("skipped")],
        key=lambda t: t["due_date"],
    )
    for task in pending[:5]:
        flag = "Overdue" if task["due_date"] < local_today().isoformat() else "Upcoming"
        st.write(
            f"**{flag}** · {task['title']} · {task['due_date']} · {STATUS_LABELS[task['status']]}"
        )
    st.subheader("Recently updated tasks")
    recent = sorted(
        snapshot["tasks"],
        key=lambda t: snapshot["task_updates"].get(str(t["id"]), t.get("completed_at") or ""),
        reverse=True,
    )
    shown = [
        t for t in recent if snapshot["task_updates"].get(str(t["id"])) or t.get("completed_at")
    ]
    for task in shown[:5]:
        st.write(f"{task['title']} · {STATUS_LABELS[task['status']]}")
    if not shown:
        st.caption("No task updates recorded yet.")
    saved_timeline(snapshot, assessment)
    render_focus_history(snapshot, FOCUS_UI)
    st.caption("Overview is read-only. Make changes in Timeline & Focus or Project Settings.")


def apply_task_status(project_id, task_id, status):
    try:
        was_complete = workspace().completion_summary(project_id)["complete"]
        before = workspace().companion(project_id)
        workspace().update_task(project_id, task_id, status)
        maybe_celebrate_completion(project_id, was_complete)
        after = workspace().companion(project_id)
        if status == "done" and len(after["earned_tasks"]) > len(before["earned_tasks"]):
            pet = workspace().snapshot(project_id)["pet"]
            milestone = len(after["earned_milestones"]) > len(before["earned_milestones"])
            st.session_state[f"pet_event_{project_id}"] = {
                "kind": "milestone_complete" if milestone else "task_complete",
                "until": time.time() + 18,
                "message": f"{pet['name']} celebrates a finished milestone!"
                if milestone
                else f"{pet['name']} celebrates your completed task and earns a treat!",
            }
        st.session_state[f"task_status_{project_id}_{task_id}"] = status
        st.session_state[f"task_done_{project_id}_{task_id}"] = status == "done"
        return True
    except (ValueError, KeyError, sqlite3.Error) as error:
        st.session_state.task_update_error = str(error)
        return False


def apply_task_statuses(project_id, task_ids, status):
    """Save same-status chat updates together and sync visible task controls."""
    try:
        was_complete = workspace().completion_summary(project_id)["complete"]
        before = workspace().companion(project_id)
        workspace().update_tasks(project_id, task_ids, status)
        maybe_celebrate_completion(project_id, was_complete)
        after = workspace().companion(project_id)
        new_rewards = len(after["earned_tasks"]) > len(before["earned_tasks"])
        milestone_reward = len(after["earned_milestones"]) > len(before["earned_milestones"])
        if status == "done" and new_rewards:
            pet = workspace().snapshot(project_id)["pet"]
            st.session_state[f"pet_event_{project_id}"] = {
                "kind": "milestone_complete" if milestone_reward else "task_complete",
                "until": time.time() + 18,
                "message": f"{pet['name']} celebrates your completed tasks and earns treats!",
            }
        for task_id in task_ids:
            st.session_state[f"task_status_{project_id}_{task_id}"] = status
            st.session_state[f"task_done_{project_id}_{task_id}"] = status == "done"
        return True
    except (ValueError, KeyError, sqlite3.Error) as error:
        st.session_state.task_update_error = str(error)
        return False


def _handle_chat_status_submit(project_id: int) -> None:
    """Apply exact chat status commands before the app redraws its task controls."""
    prompt = str(st.session_state.get(f"chat_input_{project_id}", "")).strip()
    if not prompt:
        return
    ws = workspace()
    snapshot = ws.snapshot(project_id)
    requests = _requested_task_statuses(prompt, snapshot["tasks"])
    if not requests:
        return

    ws.append_chat(project_id, "user", prompt)
    if any(len(request[2]) != 1 for request in requests):
        unresolved = next(request for request in requests if len(request[2]) != 1)
        title, _, matches = unresolved
        if not matches:
            answer = (
                f"I couldn’t find “{title}” in this project. Please check its name in Timeline & Focus. "
                "I haven’t changed anything."
            )
        else:
            milestone_titles = {str(m["id"]): m["title"] for m in snapshot["milestones"]}
            places = ", ".join(
                milestone_titles.get(str(task["milestone_id"]), "a milestone") for task in matches
            )
            answer = (
                f"I found more than one task named “{title}” ({places}). Which one do you mean? "
                "I haven’t changed anything."
            )
        ws.append_chat(project_id, "assistant", answer)
        st.session_state[f"chat_status_handled_{project_id}"] = True
        return

    task_ids = [request[2][0]["id"] for request in requests]
    if len(set(task_ids)) != len(task_ids):
        ws.append_chat(
            project_id,
            "assistant",
            "That request names the same task more than once. Nothing was changed.",
        )
        st.session_state[f"chat_status_handled_{project_id}"] = True
        return
    _, status, _ = requests[0]
    saved_before = {task["id"]: task for task in snapshot["tasks"]}
    changed_ids = [task_id for task_id in task_ids if saved_before[task_id]["status"] != status]
    already_ids = [task_id for task_id in task_ids if task_id not in changed_ids]
    if not changed_ids:
        already_names = " and ".join(f"**{saved_before[item]['title']}**" for item in task_ids)
        ws.append_chat(
            project_id,
            "assistant",
            f"{already_names} {('are' if len(task_ids) > 1 else 'is')} already marked "
            f"**{STATUS_LABELS[status]}**.",
        )
        st.session_state[f"chat_status_handled_{project_id}"] = True
        return
    earned_before = set(ws.companion(project_id).get("earned_tasks", []))
    saved_successfully = (
        apply_task_status(project_id, changed_ids[0], status)
        if len(changed_ids) == 1
        else apply_task_statuses(project_id, changed_ids, status)
    )
    if not saved_successfully:
        error = st.session_state.pop("task_update_error", "The task could not be updated.")
        titles = " and ".join(f"**{saved_before[item]['title']}**" for item in changed_ids)
        answer = f"I couldn’t update {titles}. {error} I haven’t changed anything."
    else:
        saved = {task["id"]: task for task in ws.snapshot(project_id)["tasks"]}
        if any(saved[task_id]["status"] != status for task_id in changed_ids):
            answer = "I couldn’t confirm the saved task updates. Please check Timeline & Focus."
        elif status == "done":
            answer = _completion_chat_reply(project_id, changed_ids, earned_before)
        else:
            titles = " and ".join(f"**{saved[task_id]['title']}**" for task_id in changed_ids)
            verb = "is" if len(changed_ids) == 1 else "are"
            answer = f"Updated — {titles} {verb} now **{STATUS_LABELS[status]}**."
        if already_ids:
            already_names = " and ".join(f"**{saved[item]['title']}**" for item in already_ids)
            answer += f" {already_names} {('were' if len(already_ids) > 1 else 'was')} already marked **{STATUS_LABELS[status]}**."
    ws.append_chat(project_id, "assistant", answer)
    st.session_state.pop(f"chat_error_{project_id}", None)
    st.session_state[f"chat_status_handled_{project_id}"] = True


def save_task_status(project_id, task_id):
    status = st.session_state[f"task_status_{project_id}_{task_id}"]
    apply_task_status(project_id, task_id, status)


def save_task_edit(project_id, task_id):
    try:
        workspace().edit_record(
            project_id,
            "task",
            record_id=task_id,
            title=st.session_state[f"task_title_{project_id}_{task_id}"],
            due_date=st.session_state[f"task_due_{project_id}_{task_id}"],
        )
        st.session_state.notice = "Task details saved."
    except (ValueError, KeyError, sqlite3.Error) as error:
        st.session_state.task_update_error = str(error)


def save_task_delete(project_id, task_id):
    try:
        workspace().delete_tasks(project_id, [task_id])
        st.session_state.notice = "Task deleted. Its focus history is preserved."
    except (ValueError, KeyError, sqlite3.Error) as error:
        st.session_state.task_update_error = str(error)


def house_page(project_id, read_only=False):
    ws = workspace()
    snapshot = ws.snapshot(project_id)
    pet = snapshot["pet"]
    reward = ws.companion(project_id)
    upgrades = ws.pet_upgrades(project_id)
    st.title(f"{pet['name']}'s House")
    event = st.session_state.get(f"pet_event_{project_id}", {})
    active = ws.active_focus()
    focusing = active and active["project_id"] == project_id and not active.get("paused")
    state = (
        event.get("kind", "session_finished")
        if event.get("until", 0) > time.time()
        else "focusing"
        if focusing
        else "idle"
    )
    house_colors = ["#e3ebf3", "#c4ddcc", "#b9cbea", "#dbc5e6"]
    house_level = min(3, max(0, int(upgrades.get("house", 0))))
    border = house_colors[house_level]
    st.html(f"<style>.st-key-pet_panel {{border: {2 + house_level * 2}px solid {border};}}</style>")
    with st.container(key="pet_panel"):
        room = st.radio(
            "Room",
            ["Inside", "Outside"],
            index=["Inside", "Outside"].index(pet["room"]),
            horizontal=True,
            disabled=read_only,
        )
        if room != pet["room"] and not read_only:
            ws.set_pet(project_id, room=room)
        draw_pet(state, reward, room, upgrades)
        required_tasks = [
            task
            for task in snapshot["tasks"]
            if not task.get("skipped") and not task.get("deleted")
        ]
        completed_tasks = sum(task["status"] == "done" for task in required_tasks)
        total_tasks = len(required_tasks)
        growth_level = min(2, max(0, int(reward.get("growth_stage", 0))))
        growth_label = PET_GROWTH_STAGES[growth_level]
        st.markdown(f"**{pet['name']} is growing · {growth_label}**")
        st.caption(
            f"Current project completion: {completed_tasks}/{total_tasks} required tasks. "
            "Growth is saved as your pet’s highest level; reopening a task won’t take it away."
            if total_tasks
            else "Add required tasks to start your pet’s growth journey."
        )
        st.progress(completed_tasks / total_tasks if total_tasks else 0.0)
        growth_steps = []
        for level, stage_name in enumerate(PET_GROWTH_STAGES):
            earned = level <= growth_level
            current = level == growth_level
            growth_steps.append(
                f'<div class="pg-growth-step {"earned" if earned else "locked"} '
                f'{"current" if current else ""}">'
                f'<img src="{asset(pet_growth_image(pet["type"], level))}" '
                f'alt="{stage_name} pet stage"><span>{stage_name}</span></div>'
            )
        st.html(
            f'<div class="pg-growth-track" role="group" '
            f'aria-label="{escape(pet["name"])} growth stages">'
            + '<span class="pg-growth-connector"></span>'.join(growth_steps)
            + "</div>"
        )
        st.caption(
            "Your pet grows to Youth after one-third of required tasks are completed, "
            "and to Grown when all required tasks are complete. Focus sessions celebrate effort "
            "but do not complete tasks."
        )
        if event.get("until", 0) > time.time():
            st.success(event["message"])

        pet_actions, treat_col = st.columns([1, 1.25], gap="large")
        with pet_actions:
            actions = st.columns(2, gap="small")
            if actions[0].button(
                "Give a treat",
                disabled=read_only or reward["treats"] < 1,
                key=f"feed_pet_{project_id}",
                help="Spend one treat point to feed your pet. This does not change task progress.",
                width="stretch",
            ):
                ws.feed_pet(project_id)
                st.session_state[f"pet_event_{project_id}"] = {
                    "kind": "feeding",
                    "until": time.time() + 15,
                    "message": f"{pet['name']} enjoys a snack!",
                }
                st.rerun()
            if actions[1].button(
                "Play together",
                disabled=read_only or upgrades.get("toy", 0) < 1,
                key=f"play_pet_{project_id}",
                help="Redeem the ball with treat points before playing. Playing does not spend treats.",
                width="stretch",
            ):
                st.session_state[f"pet_event_{project_id}"] = {
                    "kind": "playing",
                    "until": time.time() + 15,
                    "message": f"{pet['name']} is ready to play!",
                }
                st.rerun()
            st.caption("The room changes as you unlock toys and home upgrades.")

        with treat_col:
            with st.container(key="pet_treat_wallet"):
                wallet_image, wallet_balance = st.columns([1, 3], vertical_alignment="center")
                wallet_image.image(str(ROOT / "assets" / "item-treat.webp"), width=72)
                wallet_balance.metric("Treat points to spend", reward["treats"])
                total_earned = len(reward["earned_tasks"])
                total_spent = max(0, total_earned - reward["treats"])
                st.caption(
                    f"Earned {total_earned} total · Spent {total_spent} · Available {reward['treats']}"
                )
                st.markdown("**Treats & unlocks**")
                st.markdown(
                    "Earn **1 treat** the first time you complete each task. Reopening it does not earn another. "
                    "Feeding costs 1 treat, and upgrades show their price. Focus sessions make your "
                    "pet celebrate but do not add treats. Complete a milestone to unlock the cozy bed."
                )

            earned_tasks = len(reward["earned_tasks"])
            ball_progress = min(1.0, earned_tasks / 2)
            bed_progress = 1.0 if reward["bed"] else 0.0
            if not reward["bed"]:
                milestone_task_groups = [
                    [
                        task
                        for task in snapshot["tasks"]
                        if task["milestone_id"] == milestone["id"] and not task.get("skipped")
                    ]
                    for milestone in snapshot["milestones"]
                ]
                bed_progress = max(
                    (
                        sum(task["status"] == "done" for task in tasks) / len(tasks)
                        for tasks in milestone_task_groups
                        if tasks
                    ),
                    default=0.0,
                )
        with st.container(key="pet_unlock_progress"):
            progress_ball, progress_bed = st.columns(2, gap="large")
            with progress_ball:
                st.markdown("**Play ball**")
                ball_level = min(upgrades.get("toy", 0), PET_MAX_LEVELS["toy"])
                st.caption(
                    f"Redeemed · level {ball_level}/3"
                    if ball_level
                    else "Unlocked · redeem for 2 treats"
                    if reward["ball"]
                    else f"{earned_tasks}/2 task completions to unlock"
                )
                st.progress(ball_progress)
            with progress_bed:
                st.markdown("**Cozy bed**")
                st.caption(
                    "Redeemed"
                    if house_level > 0
                    else "Unlocked · redeem for 3 treats"
                    if reward["bed"]
                    else f"{round(bed_progress * 100)}% of a milestone complete"
                )
                st.progress(bed_progress)

        st.divider()
        st.subheader("Make this home yours")
        st.caption(
            "Choose a little upgrade for your pet's room. Each price is paid with treat points."
        )
        descriptions = {
            "toy": "Each level equips a new plush ball: blue and cream, teal and yellow, then a pastel paw-print ball.",
            "house": (
                "The first upgrade places the cozy bed and a little wall shelf."
                if house_level == 0
                else "Adds cheerful wall bunting."
                if house_level == 1
                else "Adds a cozy wall lamp."
                if house_level == 2
                else "Your shelf, bunting, and wall lamp are all in place."
            ),
            "decoration": "One purchase places a plush bone, catnip fish, and yarn ball in the room.",
        }
        images = {"house": "item-bed.webp"}
        labels = {
            "toy": "Playful ball",
            "house": "Cozy bed & room",
            "decoration": "Toy collection",
        }
        cards = st.columns(3, gap="small")
        for card, item in zip(cards, PET_SHOP):
            level = min(upgrades.get(item, 0), PET_MAX_LEVELS[item])
            max_level = PET_MAX_LEVELS[item]
            next_cost = pet_upgrade_cost(item, level)
            owned = item == "decoration" and next_cost is None
            unlocked = (
                reward["ball"]
                if item == "toy"
                else reward["bed"] or level > 0
                if item == "house"
                else True
            )
            with card:
                with st.container(key=f"pet_upgrade_{project_id}_{item}"):
                    if item == "decoration":
                        st.html(
                            f"""<div class="pg-shop-toys" role="img" aria-label="Plush bone, fish, and yarn ball" style="--pet-toy-sprite:url('{asset("pet-toys-sprite.svg")}')"><span class="pg-pet-toy pg-pet-toy-bone"></span><span class="pg-pet-toy pg-pet-toy-fish"></span><span class="pg-pet-toy pg-pet-toy-yarn"></span></div>"""
                        )
                    else:
                        preview_level = max(1, min(max_level, level + 1)) if item == "toy" else 0
                        image_name = (
                            f"pet-ball-level-{preview_level}.webp"
                            if item == "toy"
                            else images[item]
                        )
                        st.image(str(ROOT / "assets" / image_name), width=74)
                    st.markdown(f"**{labels[item]}**")
                    if item == "decoration":
                        st.caption("In the room" if owned else "One-time room decoration")
                        st.progress(1.0 if owned else 0.0)
                    else:
                        st.caption(
                            f"Level {level}/{max_level} · "
                            + ("Max level" if next_cost is None else f"next: {next_cost} treats")
                        )
                        st.progress(level / max_level)
                    st.caption(descriptions[item])
                    if item == "toy" and not reward["ball"]:
                        st.caption(
                            f"Unlock the ball after {max(0, 2 - earned_tasks)} more first-time task completion(s)."
                        )
                    elif item == "house" and not reward["bed"] and level == 0:
                        st.caption("Complete a milestone to unlock the cozy bed for redemption.")
                    elif item == "decoration" and owned:
                        st.success("All three toys are decorating the room.")
                    elif next_cost is not None and reward["treats"] < next_cost:
                        st.caption(f"Need {next_cost - reward['treats']} more treat(s).")

                    if not owned and next_cost is not None:
                        action = (
                            f"{'Redeem ball' if level == 0 else 'Upgrade ball'} · {next_cost}"
                            if item == "toy"
                            else f"{'Redeem cozy bed' if level == 0 else 'Upgrade room'} · {next_cost}"
                            if item == "house"
                            else f"Add all 3 toys · {next_cost}"
                        )
                        if st.button(
                            action,
                            disabled=read_only or not unlocked or reward["treats"] < next_cost,
                            key=f"buy_{project_id}_{item}",
                            help=descriptions[item],
                            width="stretch",
                        ):
                            ws.buy_pet_item(project_id, item)
                            st.rerun()


def record_editor(project_id):
    ws = workspace()
    snapshot = ws.snapshot(project_id)
    with st.expander("Add, edit, move or delete tasks and milestones"):
        kind = st.radio("Record type", ["task", "milestone"], horizontal=True)
        records = snapshot["tasks" if kind == "task" else "milestones"]
        lookup = {r["id"]: r for r in records}
        rid = st.selectbox(
            "Record",
            [None, *lookup],
            format_func=lambda i: "Add new" if i is None else lookup[i]["title"],
            key=f"record_{kind}_{project_id}",
        )
        record = lookup.get(rid, {})
        with st.form(f"record_edit_{kind}_{rid}_{project_id}"):
            title = st.text_input("Title", value=record.get("title", ""))
            due = st.date_input(
                "Due date",
                value=date.fromisoformat(record.get("due_date", snapshot["project"]["deadline"])),
                format="YYYY-MM-DD",
            )
            values = {"title": title, "due_date": due}
            if kind == "milestone":
                start = st.date_input(
                    "Start date",
                    value=date.fromisoformat(
                        record.get("start_date")
                        or snapshot["project"].get("start_date")
                        or local_today().isoformat()
                    ),
                    format="YYYY-MM-DD",
                )
                reason = st.text_input("Timing reason", value=record.get("rationale") or "")
                values.update(start_date=start, rationale=reason)
            else:
                phases = {m["id"]: m["title"] for m in snapshot["milestones"]}
                options = list(phases)
                mid = (
                    st.selectbox(
                        "Belongs to milestone",
                        options,
                        index=options.index(record["milestone_id"]) if record else 0,
                        format_func=phases.get,
                    )
                    if options
                    else None
                )
                priority = st.selectbox(
                    "Priority",
                    ["high", "normal", "low"],
                    index=["high", "normal", "low"].index(
                        snapshot["priorities"].get(str(rid), "normal")
                    ),
                )
                values.update(milestone_id=mid, priority=priority)
            save = st.form_submit_button("Save record")
            confirmed = st.checkbox(
                "Confirm permanent deletion, including affected task focus records. Earned rewards remain historical.",
                disabled=rid is None,
            )
            remove = st.form_submit_button("Delete record", disabled=rid is None)
        if save or remove:
            if remove and not confirmed:
                st.warning("Confirm deletion first.")
            else:
                ws.edit_record(project_id, kind, record_id=rid, delete=remove, **values)
                st.rerun()


def replanning_panel(project_id):
    ws = workspace()
    snapshot = ws.snapshot(project_id)
    project = snapshot["project"]
    current_deadline = date.fromisoformat(project["deadline"])
    with st.expander("Edit project deadline and schedule", expanded=True):
        st.caption(
            f"Current saved deadline: {pretty_day(project['deadline'])}. Choose a new date and an adjustment method. Your saved schedule stays unchanged until you save manual dates or approve an AI proposal."
        )
        method = st.radio(
            "Deadline adjustment method",
            ["Manual Adjustment", "AI-Assisted Replanning"],
            horizontal=True,
            key=f"deadline_method_{project_id}",
        )
        deadline = st.date_input(
            "New project deadline",
            value=current_deadline,
            key=f"replan_deadline_{project_id}",
            format="YYYY-MM-DD",
            help="A later date extends the available window; an earlier date shortens it and may make the remaining work infeasible.",
        )
        if method == "Manual Adjustment":
            st.caption(
                "Set dates for each milestone and unfinished required task. Completed tasks and unnecessary tasks keep their saved dates and states."
            )
            milestone_dates, task_dates = {}, {}
            with st.form(f"manual_deadline_{project_id}"):
                for phase in snapshot["milestones"]:
                    st.markdown(f"**{escape(phase['title'])}**")
                    if phase.get("start_date"):
                        phase_start = st.date_input(
                            f"Start · {phase['title']}",
                            value=date.fromisoformat(phase["start_date"]),
                            format="YYYY-MM-DD",
                            key=f"manual_phase_start_{project_id}_{phase['id']}",
                        )
                        milestone_dates[phase["id"]] = {"start_date": phase_start}
                    else:
                        st.caption(
                            f"Starts with the project · {project.get('start_date') or 'start date not set'}"
                        )
                        milestone_dates[phase["id"]] = {}
                    phase_end = st.date_input(
                        f"End · {phase['title']}",
                        value=date.fromisoformat(phase["due_date"]),
                        format="YYYY-MM-DD",
                        key=f"manual_phase_end_{project_id}_{phase['id']}",
                    )
                    milestone_dates[phase["id"]]["due_date"] = phase_end
                    for task in snapshot["tasks"]:
                        if task["milestone_id"] != phase["id"]:
                            continue
                        if task["status"] == "done" or task.get("skipped"):
                            marker = "Completed" if task["status"] == "done" else "Unnecessary"
                            st.caption(
                                f"{task['title']} · {marker} · due {pretty_day(task['due_date'])} (unchanged)"
                            )
                        else:
                            task_dates[task["id"]] = st.date_input(
                                f"Task date · {task['title']}",
                                value=date.fromisoformat(task["due_date"]),
                                format="YYYY-MM-DD",
                                key=f"manual_task_due_{project_id}_{task['id']}",
                            )
                save_manual = st.form_submit_button(
                    "Save manual deadline and dates", type="primary"
                )
            if save_manual:
                try:
                    ws.update_project_dates(
                        project_id,
                        deadline,
                        milestone_dates=milestone_dates,
                        task_dates=task_dates,
                    )
                    st.session_state.pop(f"replan_{project_id}", None)
                    notice("Manual deadline and schedule changes were saved.")
                    st.rerun()
                except (ValueError, KeyError, sqlite3.Error) as error:
                    st.error(f"Manual dates were not saved: {error}")
        else:
            st.caption(
                "AI reviews the saved deadline, remaining required work, completed tasks, and dependencies. It proposes dates only; project details, task states, focus records, and rewards are not changed by generating a proposal."
            )
            if st.button(
                "Generate AI schedule proposal",
                disabled=deadline == current_deadline,
                key=f"generate_replan_{project_id}",
            ):
                try:
                    signature = ws.replan_signature(project_id)
                    prefs = preferences()
                    with st.status(
                        "AI is reviewing the saved schedule…", expanded=False
                    ) as progress:
                        last_update = [-5]

                        def show_replan_progress(event):
                            elapsed = int(event.get("elapsed_seconds", 0))
                            if elapsed >= 75:
                                raise TimeoutError("AI replan exceeded its time limit.")
                            if elapsed - last_update[0] >= 5:
                                progress.update(
                                    label=f"AI is calculating dates… {elapsed}s",
                                    state="running",
                                )
                                last_update[0] = elapsed

                        proposal = propose_replan(
                            snapshot,
                            deadline.isoformat(),
                            model=prefs["model"],
                            client=AgentClient(host=prefs["ollama_host"], timeout=75),
                            as_of=local_today(),
                            on_progress=show_replan_progress,
                        )
                        progress.update(label="Schedule proposal ready to review", state="complete")
                    st.session_state[f"replan_{project_id}"] = {
                        "proposal": proposal,
                        "signature": signature,
                    }
                    st.rerun()
                except ModelError as error:
                    if error.code == "model_timeout":
                        st.error(
                            "No proposal was saved: Ollama did not finish within 75 seconds. "
                            "Check that the selected model is available in Ollama, then retry."
                        )
                    else:
                        st.error(f"No proposal was saved: {error}")
                except (ValueError, KeyError) as error:
                    st.error(f"No proposal was saved: {error}")
        saved = st.session_state.get(f"replan_{project_id}")
        if method == "AI-Assisted Replanning" and saved:
            proposal = saved["proposal"]
            current_signature = ws.replan_signature(project_id)
            matches_deadline = proposal["deadline"] == deadline.isoformat()
            matches_saved_state = saved["signature"] == current_signature
            st.subheader("Review proposed changes")
            st.caption("This is a preview. Nothing is saved unless you approve the proposal below.")
            st.write(proposal["explanation"])
            by_id = {t["id"]: t for t in snapshot["tasks"]}
            st.dataframe(
                [
                    {
                        "Task": by_id[int(i)]["title"] if int(i) in by_id else "Removed task",
                        "Current": by_id[int(i)]["due_date"] if int(i) in by_id else "—",
                        "Proposed": due,
                        "Status": STATUS_LABELS.get(by_id[int(i)]["status"], "Unknown")
                        if int(i) in by_id
                        else "Unknown",
                    }
                    for i, due in {
                        str(task["id"]): proposal["task_dates"].get(
                            str(task["id"]), task["due_date"]
                        )
                        for task in snapshot["tasks"]
                    }.items()
                ],
                hide_index=True,
            )
            st.write(
                f"Current project deadline: {project['deadline']} · Proposed deadline: {proposal['deadline']}"
            )
            st.dataframe(
                [
                    {
                        "Milestone": next(
                            (m["title"] for m in snapshot["milestones"] if m["id"] == int(i)), i
                        ),
                        "Current start": next(
                            (
                                m.get("start_date")
                                for m in snapshot["milestones"]
                                if m["id"] == int(i)
                            ),
                            None,
                        ),
                        "Current end": next(
                            (m["due_date"] for m in snapshot["milestones"] if m["id"] == int(i)),
                            None,
                        ),
                        **dates,
                    }
                    for i, dates in proposal["milestone_dates"].items()
                ],
                hide_index=True,
            )
            approved = st.checkbox(
                "I reviewed the revised dates and approve saving them.",
                key=f"approve_replan_{project_id}",
            )
            if not matches_deadline:
                st.warning(
                    "The selected deadline changed. Generate a proposal for this date before approving."
                )
            if not matches_saved_state:
                st.warning(
                    "Saved project data changed since this preview. Generate a fresh proposal before approving."
                )
            if st.button(
                "Approve and save revised schedule",
                disabled=not approved or not matches_deadline or not matches_saved_state,
                key=f"apply_replan_{project_id}",
            ):
                try:
                    ws.apply_replan(project_id, proposal, saved["signature"])
                    st.session_state.pop(f"replan_{project_id}", None)
                    notice(
                        "Approved AI schedule changes were saved. Completed task states and history were preserved."
                    )
                    st.rerun()
                except (ValueError, KeyError, sqlite3.Error) as error:
                    st.error(f"Proposal was not saved: {error}")
            if st.button("Reject proposal", key=f"reject_replan_{project_id}"):
                st.session_state.pop(f"replan_{project_id}", None)
                st.session_state.pop(f"approve_replan_{project_id}", None)
                notice("AI proposal rejected. Saved project dates were not changed.")
                st.rerun()


def completion_page(project_id, archived=False):
    ws = workspace()
    summary = ws.completion_summary(project_id)
    snapshot = ws.snapshot(project_id)
    pet = snapshot["pet"]
    if not summary["complete"]:
        st.info("Complete all tasks and milestones to see your celebration summary.")
        return
    st.title(f"You did it, together with {pet['name']}!")
    draw_pet("session_finished", ws.companion(project_id), pet["room"])
    st.html('<div class="pg-celebrate">✦ Every small step added up. ✦</div>')
    a, b, c = st.columns(3)
    a.metric("Completion", "100%")
    b.metric("Tasks complete", f"{summary['completed_tasks']}/{summary['required_tasks']}")
    c.metric("Milestones complete", summary["milestones"])
    st.write(f"Recorded focus: **{duration(summary['focus_seconds'])}** (minutes:seconds)")
    st.write(
        f"Started: **{summary['start_date']}** · Completed: **{summary['completed_at'][:10] if summary['completed_at'] else 'Not recorded in this legacy project'}**"
    )
    if not archived:
        confirm = st.checkbox("Archive this completed project and keep its records read-only.")
        if st.button("Archive project", disabled=not confirm):
            ws.archive_project(project_id)
            st.session_state.route = "archived"
            st.rerun()
    else:
        st.info("Archived · records, focus history, conversation and pet progress are preserved.")


def sidebar(projects):
    if "pending_project" in st.session_state:
        st.session_state.project_picker = st.session_state.pop("pending_project")
    if "pending_nav" in st.session_state:
        st.session_state.navigation = st.session_state.pop("pending_nav")
    ids = {p["id"]: p for p in projects}
    if st.session_state.get("project_picker") not in ids:
        st.session_state.project_picker = None
    selected = st.session_state.project_picker
    with st.sidebar:
        st.html(
            f'<div class="pg-brand"><img src="{asset("logo.png")}" alt="Pawgress logo"><span>Pawgress</span></div>'
        )
        if st.button("Welcome / Projects", width="stretch"):
            st.session_state.route = "home"
            st.session_state.pop("draft", None)
            st.rerun()
        if selected is not None:
            pet = workspace().snapshot(selected)["pet"]
            options = ["Overview", "Timeline & Focus", f"{pet['name']}'s House", "Project Settings"]
            if st.session_state.get("navigation") not in options:
                st.session_state.navigation = "Overview"
            st.radio("Project sections", options, key="navigation")
            st.divider()
            st.caption("YOUR PROJECTS")
            chosen = st.selectbox(
                "Choose project",
                list(ids),
                key="project_switch",
                index=list(ids).index(selected),
                label_visibility="collapsed",
                format_func=lambda i: (
                    ids[i]["display_name"] + (" · archived" if ids[i]["archived"] else "")
                ),
            )
            if chosen != selected:
                go_project(chosen)
            if st.button("＋ New project", width="stretch"):
                st.session_state.route = "create"
                st.session_state.setup_pet_name = random_pet_name()
                st.session_state.setup_pet_type = "dog"
                st.rerun()
            if workspace().completion_summary(selected)["complete"] and st.button(
                "View completion summary"
            ):
                st.session_state.route = "celebrate"
                st.rerun()
        active = workspace().active_focus()
        if active:
            st.caption("Your focus timer persists across navigation and refreshes.")
            if st.button("Return to active focus"):
                st.session_state.pending_nav = "Timeline & Focus"
                st.session_state.pending_project = active["project_id"]
                st.session_state.route = "project"
                st.rerun()
        with st.expander("Help"):
            st.write(
                "Overview summarizes. Timeline & Focus is for work and task updates. Your pet’s house has rewards. Project Settings manages the plan and preferences."
            )
        st.divider()
        st.caption("Little steps make a home.")
        st.caption("A project agent for your plans, progress and next steps.")
    return selected


FOCUS_UI = FocusUIHooks(
    workspace=workspace,
    preferences=preferences,
    duration=duration,
    draw_pet=draw_pet,
    save_focus_result=save_focus_result,
    start_focus=start_focus,
    toggle_focus=toggle_focus,
    end_focus=end_focus,
)
TASK_UI = TaskUIHooks(
    workspace=workspace,
    local_today=local_today,
    pretty_day=pretty_day,
    status_labels=STATUS_LABELS,
    progress_labels=PROGRESS_LABELS,
    save_task_status=save_task_status,
    save_task_edit=save_task_edit,
    save_task_delete=save_task_delete,
)


def main():
    st.set_page_config(
        page_title="Pawgress · Project companion", page_icon=str(LOGO_PATH), layout="wide"
    )
    st.html(f"<style>{(ROOT / 'assets' / 'theme.css').read_text()}</style>")
    try:
        ws = workspace()
        projects = ws.list_projects()
        restore_location(projects, ws)
        # The pet artwork opens chat through a top-level link. Restore the selected
        # project and its section from that link so a fresh Streamlit session does
        # not fall back to the welcome page.
        pet_chat_project = st.query_params.get("pet_chat")
        if pet_chat_project and str(pet_chat_project).isdigit():
            pet_chat_id = int(pet_chat_project)
            project = next((item for item in projects if item["id"] == pet_chat_id), None)
            if project and not project.get("archived"):
                pet_name = ws.snapshot(pet_chat_id)["pet"]["name"]
                st.session_state.project_picker = pet_chat_id
                st.session_state.navigation = f"{pet_name}'s House"
                st.session_state.route = "project"
        selected = sidebar(projects)
        persist_location(selected)
        route = st.session_state.route
        if message := st.session_state.pop("notice", None):
            st.success(message)
        if "draft" in st.session_state:
            review_plan()
        elif route == "home":
            home_page()
        elif route in {"active", "archived"}:
            project_list(route == "archived")
        elif route == "create":
            goal_form()
        elif selected is not None:
            snapshot = ws.snapshot(selected)
            archived = snapshot["project"]["archived"]
            main_col, chat_col = st.columns([2.2, 1], gap="large")
            with main_col:
                nav = st.session_state.navigation
                if route == "celebrate":
                    completion_page(selected, archived)
                elif nav == "Overview":
                    overview_page(snapshot, ws.assessment(selected, as_of=local_today()))
                    if ws.completion_summary(selected)["complete"]:
                        st.info(
                            "Project complete. Open View completion summary in the sidebar when ready."
                        )
                elif nav == "Timeline & Focus":
                    if archived:
                        saved_timeline(snapshot, ws.assessment(selected, as_of=local_today()))
                    else:
                        render_focus_panel(selected, FOCUS_UI)
                        render_execution_tasks(selected, TASK_UI)
                    render_focus_history(ws.snapshot(selected), FOCUS_UI)
                elif nav == "Project Settings":
                    if archived:
                        st.info("Archived projects are read-only.")
                    else:
                        st.title("Project Settings")
                        manage_project(snapshot, expanded=True)
                        pet_name = st.text_input(
                            "This project's pet name",
                            snapshot["pet"]["name"],
                            key=f"pet_name_{selected}",
                            max_chars=24,
                        )
                        if st.button("Save pet name"):
                            ws.set_pet(selected, name=pet_name)
                            st.rerun()
                        record_editor(selected)
                        replanning_panel(selected)
                        with st.expander("Workspace preferences and model connection"):
                            settings_page()
                else:
                    house_page(selected, archived)
            with chat_col:
                with st.container(key="persistent_chat"):
                    chat_panel(selected, read_only=archived)
        else:
            home_page()
    except (ValueError, KeyError, sqlite3.Error, ZoneInfoNotFoundError, ModelError) as error:
        display_error(error)
        st.caption("Your saved workspace has not been reset. Correct the input or return Home.")


if __name__ == "__main__":
    main()
