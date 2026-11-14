"""Pawgress's task-first Streamlit application, connected to the team modules."""

from __future__ import annotations

import os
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
from .model_client import DEFAULT_HOST, ModelError
from .planner import (
    MILESTONE_LEVELS,
    PlanningClient,
    PlanValidationError,
    generate_plan,
    propose_replan,
    validate_plan,
)
from .ui_backend import PET_SHOP, Workspace, random_pet_name

ROOT = Path(__file__).resolve().parent.parent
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


def eyebrow(text: str) -> None:
    st.html(f'<div class="pg-eyebrow">{escape(text)}</div>')


@lru_cache(maxsize=32)
def asset(name: str) -> str:
    path = ROOT / "assets" / name
    optimized = path.with_suffix(".webp")
    path = optimized if optimized.exists() else path
    mime = "image/webp" if path.suffix == ".webp" else "image/png"
    return f"data:{mime};base64," + b64encode(path.read_bytes()).decode("ascii")


def draw_pet(state: str, companion: dict | None = None, room: str = "Inside") -> None:
    companion = companion or {"stage": 0, "bed": False, "ball": False, "treats": 0}
    settings = preferences()
    selected = st.session_state.get("project_picker")
    pet = (
        workspace().snapshot(selected)["pet"]
        if selected
        else {"type": "dog", "name": settings["pet_name"]}
    )
    name = escape(pet["name"], quote=True)
    outside = room == "Outside"
    stage = min(3, companion["stage"])
    world = f"world-{stage}.png" if outside else "room.png"
    extra = ""
    if not outside:
        for unlocked, file, css, alt in (
            (companion["bed"], "item-bed.png", "pg-bed", "Unlocked cozy bed"),
            (companion["ball"], "item-ball.png", "pg-ball", "Unlocked toy ball"),
            (
                companion["treats"] > 0 or state == "feeding",
                "item-treat.png",
                "pg-treat",
                "Treat bowl",
            ),
        ):
            if unlocked:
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
    dog_pose = {
        "feeding": "idle",
        "playing": "focusing",
        "task_complete": "session_finished",
        "milestone_complete": "session_finished",
    }.get(state, state)
    if pet["type"] == "cat":
        happy = state in {
            "session_finished",
            "feeding",
            "playing",
            "task_complete",
            "milestone_complete",
        }
        st.html(f'''<div class="pg-cat-home pg-pet-{state} {"pg-cat-moving" if moving else ""}" aria-label="{name}, {state_alt}">
          <svg viewBox="0 0 460 260" role="img" aria-label="Cat companion">
          <rect width="460" height="260" rx="24" fill="{"#deeee5" if outside else "#f5e7da"}"/>
          <ellipse cx="230" cy="226" rx="115" ry="14" fill="#d9c8b4"/>
          <path d="M280 205 Q370 180 325 140" fill="none" stroke="#daaa75" stroke-width="22" stroke-linecap="round"/>
          <ellipse cx="230" cy="184" rx="65" ry="47" fill="#daaa75"/>
          <path d="M164 121 L168 49 L211 83 Q235 69 254 83 L295 49 L296 127Z" fill="#daaa75"/>
          <path d="M176 87 L179 65 L195 83 M271 83 L284 65 L285 91" stroke="#e9b5ac" stroke-width="10"/>
          <ellipse cx="230" cy="125" rx="69" ry="52" fill="#ecc491"/>
          <path d="M192 119 q8 {-10 if happy else -5} 16 0 M251 119 q8 {-10 if happy else -5} 16 0" fill="none" stroke="#554435" stroke-width="5" stroke-linecap="round"/>
          <path d="M224 134 L236 134 L230 141Z" fill="#b87773"/><path d="M230 141 q-9 14 -17 3 M230 141 q9 14 17 3" fill="none" stroke="#554435" stroke-width="3"/>
          <path d="M180 137 L143 131 M181 146 L144 153 M280 137 L318 131 M280 146 L318 153" stroke="#80654b" stroke-width="2"/>
          <text x="230" y="247" text-anchor="middle" fill="#554435" font-size="16">{name}</text>
          </svg><div class="pg-pet-items">{"🛏️" if companion["bed"] else ""} {"⚽" if companion["ball"] else ""} {"🥣" if companion["treats"] else ""}</div></div>''')
        return
    st.html(f'''<div class="pg-scene {"outside" if outside else "inside"} pg-pet-{state}" data-pet-state="{state}" aria-label="{name}, {state_alt}">
      <img class="pg-world" src="{asset(world)}" alt="{"Home construction stage " + str(stage) if outside else "Your companion’s sunlit room"}">
      {extra}<img class="pg-dog {"building" if state == "focusing" and moving else ""}" src="{asset(dog_pose + ".png")}" alt="{name}, {state_alt}">
    </div>''')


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
            with st.expander("Availability and resource limits"):
                unavailable_text = st.text_input(
                    "Unavailable or booked dates",
                    placeholder="YYYY-MM-DD, YYYY-MM-DD",
                    help="Enter exact dates separated by commas. These dates will not receive planned work.",
                    key="goal_unavailable_dates",
                )
                weekdays = st.multiselect(
                    "Available weekdays",
                    options=list(range(7)),
                    default=list(range(7)),
                    format_func=lambda day: WEEKDAYS[day],
                    key="goal_available_weekdays",
                )
                daily_hours = st.number_input(
                    "Maximum work per day in hours (0 = no limit)",
                    min_value=0.0,
                    max_value=24.0,
                    value=0.0,
                    step=0.5,
                    key="goal_daily_hours",
                )
                use_budget = st.checkbox("Set a budget limit", key="goal_use_budget")
                budget_amount = st.number_input(
                    "Budget amount",
                    min_value=0.0,
                    value=0.0,
                    step=50.0,
                    key="goal_budget_amount",
                )
                budget_currency = st.selectbox(
                    "Budget currency",
                    ["USD", "EUR", "GBP", "JPY", "CNY"],
                    key="goal_budget_currency",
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
                    unavailable_dates = [
                        value.strip() for value in unavailable_text.split(",") if value.strip()
                    ]
                    constraints = {
                        "unavailable_dates": unavailable_dates,
                        "available_weekdays": weekdays,
                        "daily_capacity_minutes": int(round(daily_hours * 60))
                        if daily_hours > 0
                        else None,
                        "budget_amount": budget_amount if use_budget else None,
                        "budget_currency": budget_currency,
                    }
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
                            constraints=constraints,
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
                        "constraints": plan.get("applied_constraints", constraints),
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


@st.fragment(run_every=1)
def live_focus_clock(project_id):
    active = workspace().active_focus()
    if active and active["project_id"] == project_id:
        elapsed = workspace().focus_elapsed(active)
        remaining = max(0, preferences()["focus_minutes"] * 60 - int(elapsed))
        st.metric("Remaining focus time", duration(remaining))
        st.caption(
            f"{duration(elapsed)} active time · {'Paused' if active.get('paused') else 'Running'}"
        )
        if remaining == 0:
            st.info("Target reached. End the session to save; active time continues until then.")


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
            was_complete = workspace().completion_summary(project_id)["complete"]
            before = workspace().companion(project_id)
            workspace().update_task(
                project_id,
                finished["task_id"],
                "done" if status == "Completed" else "in_progress",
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


@st.fragment
def focus_panel(project_id: int) -> None:
    ws = workspace()
    snapshot = ws.snapshot(project_id)
    active = ws.active_focus()
    st.subheader("Time to focus")
    if active:
        if active["project_id"] != project_id:
            st.info(
                "A session is running in another project. Return there before starting another."
            )
            return
        task = next(t for t in snapshot["tasks"] if t["id"] == active["task_id"])
        st.write(f"**{task['title']}**")
        pause = "Resume focus" if active.get("paused") else "Pause focus"
        controls = st.columns([1, 1, 3])
        controls[0].button(pause, on_click=toggle_focus, args=(project_id,))
        controls[1].button(
            "End session",
            disabled=ws.focus_elapsed(active) < 1,
            on_click=end_focus,
            args=(project_id,),
        )
    else:
        finished = st.session_state.get("finished_focus")
        if error := st.session_state.pop("focus_start_error", None):
            st.error(error)
        if finished and finished["project_id"] == project_id:
            st.success(
                f"Saved {duration(finished['seconds'])} of focused time. Pauses are excluded."
            )
            if error := st.session_state.pop("focus_result_error", None):
                st.error(error)
            st.radio(
                "After this session",
                ["Leave unchanged", "In Progress", "Completed"],
                key="focus_finish_choice",
            )
            st.button("Save session choice", on_click=save_focus_result, args=(project_id,))
        tasks = [t for t in snapshot["tasks"] if t["status"] != "done" and not t.get("skipped")]
        if tasks:
            lookup = {t["id"]: t for t in tasks}
            task_key = f"focus_task_{project_id}"
            if st.session_state.get(task_key) not in lookup:
                st.session_state[task_key] = tasks[0]["id"]
            st.selectbox(
                "Task to focus on",
                list(lookup),
                format_func=lambda i: lookup[i]["title"],
                key=task_key,
            )
            st.caption(
                f"Target: {preferences()['focus_minutes']} minutes. Ending focus never automatically completes a task."
            )
            st.button(
                "Start focus session",
                type="primary",
                on_click=start_focus,
                args=(project_id,),
            )
        else:
            st.info("No unfinished tasks. Review completion below.")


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


def focus_history(snapshot: dict) -> None:
    with st.expander(f"Saved focus sessions · {len(snapshot['focus_sessions'])}"):
        tasks = {t["id"]: t["title"] for t in snapshot["tasks"] + snapshot.get("deleted_tasks", [])}
        if not snapshot["focus_sessions"]:
            st.caption("Your next focused moment can start with one small task.")
        else:
            st.dataframe(
                [
                    {
                        "Task": tasks.get(s["task_id"], "Task"),
                        "Focus time": duration(s["duration_seconds"]),
                        "Ended": datetime.fromisoformat(s["ended_at"])
                        .astimezone(ZoneInfo(preferences()["timezone"]))
                        .strftime("%b %d, %H:%M"),
                    }
                    for s in reversed(snapshot["focus_sessions"])
                ],
                hide_index=True,
                width="stretch",
            )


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
        st.caption("Dog companion · current release. More companions can join later.")
        st.caption(
            f"Pawgress version {APP_VERSION} · final-answer chat and existing-project editor"
        )


def chat_panel(project_id: int | None, read_only=False) -> None:
    ws = workspace()
    with st.container(key="chat_panel"):
        eyebrow("YOUR PROJECT AGENT")
        pet = ws.snapshot(project_id)["pet"] if project_id else None
        st.subheader(f"Chat with {pet['name']}" if project_id else "Plan with Pawgress")
        st.caption("A clear next step, with a little company along the way.")
        conversation = st.container(height=380, border=False, key="chat_history", autoscroll=True)
        with conversation:
            history = ws.chat_history(project_id) if project_id else []
            if not history:
                with st.chat_message(
                    "assistant",
                    avatar=("🐱" if pet["type"] == "cat" else "🐶") if pet else "🐾",
                ):
                    st.write(
                        "Tell me what’s on your mind—‘I’m stuck’, ‘I only have 20 minutes’, or a question about your project. English and 中文 are welcome."
                        if project_id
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
                with st.chat_message(
                    message["role"],
                    avatar=("🐱" if pet["type"] == "cat" else "🐶")
                    if message["role"] == "assistant" and pet
                    else None,
                ):
                    st.markdown(message["content"])
                    if message.get("activity"):
                        if isinstance(message["activity"], dict) and message["activity"].get(
                            "truncated"
                        ):
                            st.caption(
                                "Partial answer · the model reached its output limit. Continue below if you need the rest."
                            )
        if read_only:
            st.caption("Archived project · saved conversation is read-only.")
            return
        prompt = None
        retry = False
        if project_id:
            last_reply = history[-1] if history else {}
            if (
                last_reply.get("role") == "assistant"
                and isinstance(last_reply.get("activity"), dict)
                and last_reply["activity"].get("truncated")
            ):
                if st.button("Continue reply", key=f"continue_reply_{project_id}"):
                    prompt = "Please continue your previous answer briefly, without repeating what you already said."
            a, b, c = st.columns(3, gap="small")
            for column, label, question in (
                (a, "Progress", "Am I on track?"),
                (b, "Next step", "What should I focus on next?"),
                (c, "Risks", "Which unfinished tasks need attention and why?"),
            ):
                if column.button(label, key=f"chat_{label}_{project_id}", width="stretch"):
                    prompt = question
        typed = st.chat_input(
            "Tell me what’s on your mind…",
            key=f"chat_input_{project_id}",
            disabled=project_id is None,
            max_chars=2000,
        )
        prompt = typed or prompt
        st.caption(
            "Understands everyday messages and reads your saved project. Use Manage project to edit dates or delete; chat suggestions do not change saved work."
        )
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
                with conversation:
                    if not retry:
                        with st.chat_message("user"):
                            st.markdown(prompt)
                    with st.chat_message(
                        "assistant",
                        avatar="🐱"
                        if project_id and ws.snapshot(project_id)["pet"]["type"] == "cat"
                        else "🐶",
                    ):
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


def home_page():
    st.title("Welcome to Pawgress")
    st.write("Create an AI plan, make progress, and build a home with your companion.")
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
    with st.expander("How to use Pawgress"):
        st.markdown(
            "1. Create a project and choose a dog or cat.\n2. Review the AI plan and save it.\n3. Use Timeline & Focus to work and update tasks.\n4. Spend earned treat points in your pet’s house.\n5. Edit the plan in Project Settings.\n6. Review your completion summary and archive when finished."
        )
        st.caption(
            "AI can suggest schedules and explain saved records. Review its suggestions; chat does not silently edit your project."
        )


def project_list(archived=False):
    st.title("Archived projects" if archived else "Your active projects")
    projects = [p for p in workspace().list_projects() if p["archived"] == archived]
    if not projects:
        st.info("No projects here yet.")
    for project in projects:
        with st.container(border=True):
            st.write(f"**{project['display_name']}**")
            st.caption(
                f"Deadline: {project['deadline']} · {'Read-only archive' if archived else 'Active'}"
            )
            if st.button("Open", key=f"open_{project['id']}"):
                go_project(project["id"])


def overview_page(snapshot, assessment):
    project = snapshot["project"]
    st.title(project["display_name"])
    st.caption(
        f"Today: {local_today().isoformat()} · Deadline: {project['deadline']} · {snapshot['pet']['name']} the {snapshot['pet']['type']}"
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
    focus_history(snapshot)
    st.caption("Overview is read-only. Make changes in Timeline & Focus or Project Settings.")


def save_task_status(project_id, task_id):
    try:
        status = st.session_state[f"task_status_{project_id}_{task_id}"]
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
    except (ValueError, KeyError, sqlite3.Error) as error:
        st.session_state.task_update_error = str(error)


def save_task_skipped(project_id, task_id):
    key = f"task_skipped_{project_id}_{task_id}"
    try:
        was_complete = workspace().completion_summary(project_id)["complete"]
        workspace().set_task_skipped(project_id, task_id, st.session_state[key])
        maybe_celebrate_completion(project_id, was_complete)
    except (ValueError, KeyError, sqlite3.Error) as error:
        st.session_state.task_update_error = str(error)


def save_bulk_update(project_id):
    try:
        was_complete = workspace().completion_summary(project_id)["complete"]
        before = workspace().companion(project_id)
        status = st.session_state.get(f"bulk_status_{project_id}", "not_started")
        workspace().update_tasks(
            project_id,
            st.session_state.get(f"bulk_ids_{project_id}", []),
            status,
        )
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
                else f"{pet['name']} celebrates the newly completed tasks!",
            }
    except (ValueError, KeyError, sqlite3.Error) as error:
        st.session_state.task_update_error = str(error)


def save_bulk_delete(project_id):
    try:
        workspace().delete_tasks(project_id, st.session_state.get(f"bulk_ids_{project_id}", []))
        st.session_state[f"bulk_ids_{project_id}"] = []
    except (ValueError, KeyError, sqlite3.Error) as error:
        st.session_state.task_update_error = str(error)


def save_bulk_skip(project_id):
    try:
        was_complete = workspace().completion_summary(project_id)["complete"]
        workspace().set_tasks_skipped(
            project_id, st.session_state.get(f"bulk_ids_{project_id}", []), True
        )
        maybe_celebrate_completion(project_id, was_complete)
        st.session_state[f"bulk_ids_{project_id}"] = []
    except (ValueError, KeyError, sqlite3.Error) as error:
        st.session_state.task_update_error = str(error)


@st.fragment
def execution_tasks(project_id):
    ws = workspace()
    snapshot = ws.snapshot(project_id)
    tasks, phases = snapshot["tasks"], snapshot["milestones"]
    names = {m["id"]: m["title"] for m in phases}
    st.subheader("Tasks and milestones")
    if error := st.session_state.pop("task_update_error", None):
        st.error(error)
    a, b = st.columns(2)
    status = a.selectbox(
        "Filter by status",
        ["all", *STATUS_LABELS],
        format_func=lambda x: "All statuses" if x == "all" else STATUS_LABELS[x],
    )
    milestone = b.selectbox(
        "Filter by milestone",
        [None, *names],
        format_func=lambda x: "All milestones" if x is None else names[x],
    )
    due_filter = a.selectbox("Filter by deadline", ["Any date", "Today", "Next 7 days", "Overdue"])
    order = b.selectbox("Sort tasks", ["Deadline", "Priority", "Completion status"])
    today = local_today()
    show_unnecessary = st.checkbox("Show unnecessary tasks", key=f"show_skipped_{project_id}")

    def visible(t):
        days = (date.fromisoformat(t["due_date"]) - today).days
        return (
            (status == "all" or t["status"] == status)
            and (show_unnecessary or not t.get("skipped"))
            and (milestone is None or t["milestone_id"] == milestone)
            and (
                due_filter == "Any date"
                or (due_filter == "Today" and days == 0)
                or (due_filter == "Next 7 days" and 0 <= days <= 7)
                or (due_filter == "Overdue" and days < 0 and t["status"] != "done")
            )
        )

    filtered = [t for t in tasks if visible(t)]
    priority_rank = {"high": 0, "normal": 1, "low": 2}
    status_rank = {"blocked": 0, "in_progress": 1, "not_started": 2, "done": 3}
    filtered.sort(
        key=lambda t: (
            priority_rank[snapshot["priorities"].get(str(t["id"]), "normal")]
            if order == "Priority"
            else status_rank[t["status"]]
            if order == "Completion status"
            else t["due_date"],
            t["due_date"],
            t["id"],
        )
    )
    if not filtered:
        st.info("No tasks match these filters.")
    for task in filtered:
        summary = (
            f"{task['title']}  ·  {pretty_day(task['due_date'])}  ·  "
            f"{STATUS_LABELS[task['status']]}" + ("  ·  Unnecessary" if task.get("skipped") else "")
        )
        with st.expander(summary, expanded=False):
            deps = [
                next((other["title"] for other in tasks if other["id"] == dep), f"task {dep}")
                for dep in task.get("depends_on", [])
            ]
            st.caption(
                f"{names[task['milestone_id']]} · Due {pretty_day(task['due_date'])} · "
                f"Priority: {snapshot['priorities'].get(str(task['id']), 'normal')}"
                + (" · Prerequisites: " + ", ".join(deps) if deps else "")
            )
            with st.form(f"task_form_{task['id']}"):
                left, right = st.columns([3, 1], vertical_alignment="bottom")
                left.selectbox(
                    "Status",
                    list(STATUS_LABELS),
                    index=list(STATUS_LABELS).index(task["status"]),
                    format_func=STATUS_LABELS.get,
                    key=f"task_status_{project_id}_{task['id']}",
                )
                right.form_submit_button(
                    "Save status",
                    key=f"update_{task['id']}",
                    on_click=save_task_status,
                    args=(project_id, task["id"]),
                    width="stretch",
                )
            st.checkbox(
                "Mark unnecessary (excluded from progress)",
                value=bool(task.get("skipped")),
                key=f"task_skipped_{project_id}_{task['id']}",
                on_change=save_task_skipped,
                args=(project_id, task["id"]),
            )
    lookup = {t["id"]: t for t in filtered}
    ids = st.multiselect(
        "Select tasks for bulk update",
        list(lookup),
        format_func=lambda i: lookup[i]["title"],
        key=f"bulk_ids_{project_id}",
    )
    new_status = st.selectbox(
        "Bulk status",
        list(STATUS_LABELS),
        format_func=STATUS_LABELS.get,
        key=f"bulk_status_{project_id}",
    )
    st.caption(f"{len(ids)} selected tasks will be changed. Only their saved IDs are affected.")
    confirm = st.checkbox(
        f"Confirm updating these {len(ids)} selected tasks.",
        key=f"bulk_confirm_{project_id}_{','.join(map(str, sorted(ids)))}_{new_status}",
    )
    st.button(
        "Apply bulk update",
        disabled=not ids or not confirm,
        on_click=save_bulk_update,
        args=(project_id,),
    )
    delete_confirm = st.checkbox(
        f"Confirm removing these {len(ids)} tasks from the active project. Saved task and focus history will be retained.",
        key=f"bulk_delete_confirm_{project_id}_{','.join(map(str, sorted(ids)))}",
    )
    st.button(
        "Delete selected tasks",
        disabled=not ids or not delete_confirm,
        on_click=save_bulk_delete,
        args=(project_id,),
    )
    skip_confirm = st.checkbox(
        f"Confirm marking these {len(ids)} selected tasks unnecessary.",
        key=f"bulk_skip_confirm_{project_id}_{','.join(map(str, sorted(ids)))}",
    )
    st.button(
        "Mark selected unnecessary",
        disabled=not ids or not skip_confirm,
        on_click=save_bulk_skip,
        args=(project_id,),
    )
    st.caption(
        "Skipped tasks remain saved but leave the progress denominator. Deleted tasks and their linked focus records are removed. Completed tasks count toward progress; blocked tasks remain unfinished and can block dependent tasks."
    )
    mid = (
        st.selectbox("Milestone to complete", list(names), format_func=names.get) if names else None
    )
    count = (
        sum(t["milestone_id"] == mid and not t.get("skipped") for t in tasks)
        if mid is not None
        else 0
    )
    confirmed = st.checkbox(
        f"Confirm that all {count} required tasks in this milestone are complete.",
        key=f"milestone_confirm_{project_id}_{mid}",
    )
    if st.button("Confirm milestone completion", disabled=not count or not confirmed):
        try:
            ws.complete_milestone(project_id, mid)
            st.success("Milestone completion verified from saved task states.")
        except ValueError as error:
            st.error(str(error))
    assessment = ws.assessment(project_id, as_of=local_today())
    st.write(
        f"**Updated progress: {assessment['percent_complete']}% · {PROGRESS_LABELS[assessment['status']]}**"
    )
    st.caption(assessment["reason"])


def house_page(project_id, read_only=False):
    ws = workspace()
    snapshot = ws.snapshot(project_id)
    pet = snapshot["pet"]
    reward = ws.companion(project_id)
    st.title(f"{pet['name']}'s House")
    st.caption(f"Your {pet['type']} companion · {reward['treats']} treat points available")
    room = st.radio(
        "Environment",
        ["Inside", "Outside"],
        index=["Inside", "Outside"].index(pet["room"]),
        horizontal=True,
        disabled=read_only,
    )
    if room != pet["room"] and not read_only:
        ws.set_pet(project_id, room=room)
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
    upgrades = ws.pet_upgrades(project_id)
    house_colors = ["#e3ebf3", "#c4ddcc", "#b9cbea", "#dbc5e6"]
    border = house_colors[upgrades.get("house", 0)]
    st.html(
        f"<style>.st-key-pet_panel {{border: {2 + upgrades.get('house', 0) * 2}px solid {border}; border-radius:24px; padding:.5rem; background:{border}33;}}</style>"
    )
    with st.container(key="pet_panel"):
        draw_pet(state, reward, room)
        if upgrades:
            st.caption(
                f"Home level {upgrades.get('house', 0)} · Toy level {upgrades.get('toy', 0)} · Decorations {upgrades.get('decoration', 0)}"
            )
    if event.get("until", 0) > time.time():
        st.success(event["message"])
    st.write(
        f"**{len(reward['earned_tasks'])}** first-time task treats earned · **{len(reward['earned_milestones'])}** milestone celebrations"
    )
    st.caption(
        "Each task earns one treat the first time it is completed. Reopening it never duplicates the reward. Rewards and upgrades stay with this project."
    )
    ball_progress = min(1.0, len(reward["earned_tasks"]) / 2)
    bed_progress = 1.0 if reward["bed"] else 0.0
    if not reward["bed"]:
        milestone_tasks = {
            milestone["id"]: [
                task
                for task in snapshot["tasks"]
                if task["milestone_id"] == milestone["id"] and not task.get("skipped")
            ]
            for milestone in snapshot["milestones"]
        }
        best = max(
            (
                sum(task["status"] == "done" for task in tasks) / len(tasks)
                for tasks in milestone_tasks.values()
                if tasks
            ),
            default=0.0,
        )
        bed_progress = best
    bed_done = round(bed_progress * 100)
    bed_label = (
        "Unlocked" if reward["bed"] else f"{bed_done}% of one milestone's required tasks complete"
    )
    ball_label = (
        "Unlocked"
        if reward["ball"]
        else f"{len(reward['earned_tasks'])}/2 first-time task completions"
    )
    p1, p2 = st.columns(2)
    with p1:
        st.markdown(f"**Toy ball** · {ball_label}")
        st.progress(ball_progress)
    with p2:
        st.markdown(f"**Cozy bed** · {bed_label}")
        st.progress(bed_progress)
    st.caption(
        "Toy upgrades cost 2 treat points, house upgrades cost 3, and decorations cost 1. Each can be upgraded up to three times."
    )
    a, b = st.columns(2)
    if a.button("Give a treat", disabled=read_only or reward["treats"] < 1):
        ws.feed_pet(project_id)
        st.session_state[f"pet_event_{project_id}"] = {
            "kind": "feeding",
            "until": time.time() + 15,
            "message": f"{pet['name']} enjoys a snack!",
        }
        st.rerun()
    if b.button("Play together", disabled=read_only or not reward["ball"]):
        st.session_state[f"pet_event_{project_id}"] = {
            "kind": "playing",
            "until": time.time() + 15,
            "message": f"{pet['name']} is ready to play!",
        }
        st.rerun()
    upgrades = ws.pet_upgrades(project_id)
    st.subheader("Make this home yours")
    for item, cost in PET_SHOP.items():
        level = upgrades.get(item, 0)
        st.write(f"{item.title()} · level {level}/3 · next upgrade: {cost} treat points")
        if st.button(
            f"Upgrade {item}",
            disabled=read_only or level >= 3 or reward["treats"] < cost,
            key=f"buy_{project_id}_{item}",
        ):
            ws.buy_pet_item(project_id, item)
            st.rerun()
    st.html(
        f'<div class="pg-upgrade-display" aria-label="Saved home upgrades">{"🧸" * upgrades.get("toy", 0)} {"🏡" * upgrades.get("house", 0)} {"🌿" * upgrades.get("decoration", 0)}</div>'
    )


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
                    with st.spinner("Reviewing remaining work and dependencies…"):
                        proposal = propose_replan(
                            snapshot,
                            deadline.isoformat(),
                            model=prefs["model"],
                            client=AgentClient(host=prefs["ollama_host"], timeout=180),
                            as_of=local_today(),
                        )
                    st.session_state[f"replan_{project_id}"] = {
                        "proposal": proposal,
                        "signature": signature,
                    }
                    st.rerun()
                except (ValueError, KeyError, ModelError) as error:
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
        st.markdown("## 🐾 Pawgress")
        if st.button("Welcome / Projects"):
            st.session_state.route = "home"
            st.session_state.pop("draft", None)
            st.rerun()
        if selected is not None:
            chosen = st.selectbox(
                "Choose project",
                list(ids),
                key="project_switch",
                index=list(ids).index(selected),
                format_func=lambda i: (
                    ids[i]["display_name"] + (" · archived" if ids[i]["archived"] else "")
                ),
            )
            if chosen != selected:
                go_project(chosen)
            pet = workspace().snapshot(selected)["pet"]
            options = ["Overview", "Timeline & Focus", f"{pet['name']}'s House", "Project Settings"]
            if st.session_state.get("navigation") not in options:
                st.session_state.navigation = "Overview"
            st.radio("Project sections", options, key="navigation")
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
    return selected


def main():
    st.set_page_config(page_title="Pawgress · Project companion", page_icon="🐾", layout="wide")
    st.html(f"<style>{(ROOT / 'assets' / 'theme.css').read_text()}</style>")
    st.session_state.setdefault("route", "home")
    try:
        ws = workspace()
        selected = sidebar(ws.list_projects())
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
                        focus_panel(selected)
                        live_focus_clock(selected)
                        execution_tasks(selected)
                    focus_history(ws.snapshot(selected))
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
                    with st.expander("Project assistant", expanded=True):
                        chat_panel(selected, read_only=archived)
        else:
            home_page()
    except (ValueError, KeyError, sqlite3.Error, ZoneInfoNotFoundError, ModelError) as error:
        display_error(error)
        st.caption("Your saved workspace has not been reset. Correct the input or return Home.")


if __name__ == "__main__":
    main()
