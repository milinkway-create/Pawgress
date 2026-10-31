"""Pawgress's task-first Streamlit application, connected to the team modules."""

from __future__ import annotations

import os
import sqlite3
import time
from base64 import b64encode
from datetime import date, datetime, timedelta, timezone
from functools import lru_cache
from html import escape
from pathlib import Path
from uuid import uuid4
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import streamlit as st

from agent import AgentError, ask_project_agent
from agent import OllamaClient as AgentClient
from db import DEFAULT_DB_PATH
from model_client import DEFAULT_HOST, ModelError
from planner import (
    MILESTONE_LEVELS,
    PlanningClient,
    PlanValidationError,
    generate_plan,
    validate_plan,
)
from ui_backend import Workspace

ROOT = Path(__file__).resolve().parent
APP_VERSION = "2026.10.31.3"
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
    "insufficient_data": "No tasks yet",
}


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
    name = escape(settings["pet_name"], quote=True)
    outside = room == "Outside"
    stage = min(3, companion["stage"])
    world = f"world-{stage}.png" if outside else "room.png"
    extra = ""
    if not outside:
        for unlocked, file, css, alt in (
            (companion["bed"], "item-bed.png", "pg-bed", "Unlocked cozy bed"),
            (companion["ball"], "item-ball.png", "pg-ball", "Unlocked toy ball"),
            (companion["treats"] > 0, "item-treat.png", "pg-treat", "Treat bowl"),
        ):
            if unlocked:
                extra += f'<img class="{css}" src="{asset(file)}" alt="{alt}">'
    state_alt = {
        "idle": "waiting for your next step",
        "focusing": "building alongside you",
        "session_finished": "celebrating a saved focus session",
    }[state]
    moving = state == "focusing" and not settings["reduced_motion"]
    st.html(f'''<div class="pg-scene {"outside" if outside else "inside"}" data-pet-state="{state}">
      <img class="pg-world" src="{asset(world)}" alt="{"Home construction stage " + str(stage) if outside else "Your companion’s sunlit room"}">
      {extra}<img class="pg-dog {"building" if moving else ""}" src="{asset(state + ".png")}" alt="{name}, {state_alt}">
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
        "token": uuid4().hex,
    }


def welcome_preview() -> None:
    preview = example_draft()
    milestones = preview["plan"]["milestones"]
    with st.container(key="welcome_panel"):
        st.html('<span class="pg-chip insufficient_data">Example preview</span>')
        details, companion = st.columns([1, 1.2], vertical_alignment="center")
        with details:
            st.subheader("A little progress. A place to grow.")
            st.write("Turn your next big idea into small steps, with a companion by your side.")
            st.caption(
                "Explore this sample workspace. Your own projects start when you review and save a plan."
            )
            if st.button(
                "Create your project", type="primary", icon=":material/add:", width="stretch"
            ):
                st.session_state.creating_project = True
                st.rerun()
            if st.button("Explore with an example", icon=":material/wand_stars:", width="stretch"):
                st.session_state.draft = preview
                st.rerun()
        with companion:
            room = st.segmented_control(
                "Home preview",
                ["Inside", "Outside"],
                default="Inside",
                required=True,
                key="preview_room",
            )
            draw_pet("idle", room=room)
            st.caption("Meet your companion. Tasks earn treats; milestones help build your home.")
    with st.container(key="preview_tasks"):
        eyebrow("YOUR NEXT SMALL STEPS")
        st.subheader("Your tasks")
        st.caption(f"{preview['title']} · 6 sample tasks · not saved")
        for milestone in milestones:
            for task in milestone["tasks"]:
                st.html(f"""<div class="pg-preview-task">
                  <div><div class="pg-preview-task-title">{escape(task["title"])}</div>
                  <div class="pg-task-meta">{escape(milestone["title"])} · {pretty_day(task["due_date"])}</div></div>
                  <span class="pg-chip insufficient_data">To do</span>
                </div>""")
        st.caption(
            "Review and save the example to try task updates, focus sessions and companion rewards. No model is needed for the example."
        )
    with st.container(key="preview_timeline"):
        eyebrow("THE PATH AHEAD")
        st.subheader("Timeline preview")
        st.caption("Three sample milestones. You can edit their steps and dates before saving.")
        for milestone in milestones:
            st.html(f"""<div class="pg-timeline"><div class="pg-timeline-item">
              <div class="pg-timeline-title">{escape(milestone["title"])}</div>
              <div class="pg-task-meta">{pretty_day(milestone["due_date"])} · {len(milestone["tasks"])} tasks</div>
            </div></div>""")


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


def goal_form() -> None:
    with st.container(key="goal_panel"):
        eyebrow("A NEW CHAPTER")
        st.subheader("What are you working toward?")
        st.caption("Start with a goal. Review the plan together before saving anything.")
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
                key="goal_start",
            )
            deadline = st.date_input(
                "Target date",
                value=local_today() + timedelta(days=21),
                min_value=planning_start_day(),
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
                        "token": uuid4().hex,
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
        with st.form(f"review_{token}"):
            title = st.text_input("Project name", value=draft["title"], max_chars=100)
            project_start = None
            if draft.get("start_date"):
                project_start = st.date_input(
                    "Project start date",
                    value=date.fromisoformat(draft["start_date"]),
                    min_value=planning_start_day(),
                    key=f"project_start_{token}",
                )
            deadline = st.date_input(
                "Project deadline",
                value=date.fromisoformat(draft["deadline"]),
                min_value=local_today(),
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
                            key=f"m_start_{token}_{index}",
                        )
                    due = st.date_input(
                        f"Milestone {index + 1} target",
                        value=date.fromisoformat(milestone["due_date"]),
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
                            {"title": t["title"], "due_date": date.fromisoformat(t["due_date"])}
                            for t in milestone["tasks"]
                        ],
                        key=f"review_tasks_{token}_{index}",
                        hide_index=True,
                        num_rows="dynamic",
                        width="stretch",
                        column_config={
                            "title": st.column_config.TextColumn(
                                "Task", required=True, max_chars=200
                            ),
                            "due_date": st.column_config.DateColumn(
                                "Target date", required=True, format="MMM D, YYYY"
                            ),
                        },
                    )
                    clean_tasks = []
                    for task in tasks:
                        task_date = task.get("due_date")
                        if isinstance(task_date, datetime):
                            task_date = task_date.date()
                        clean_tasks.append(
                            {
                                "title": task.get("title"),
                                "due_date": task_date.isoformat()
                                if isinstance(task_date, date)
                                else task_date,
                            }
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
                        {"milestones": milestones}, deadline.isoformat(), start_date=earliest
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
                    )
                    workspace().snapshot(project_id)
                    st.session_state.pending_project = project_id
                    st.session_state.pending_nav = "Overview"
                    st.session_state.pop("draft", None)
                    notice("Your plan is saved. Let’s take the first small step.")
                    st.rerun()
                except (ValueError, KeyError, sqlite3.Error) as error:
                    display_error(error)
        if st.button("Discard draft", icon=":material/close:"):
            st.session_state.pop("draft", None)
            st.rerun()


def project_summary(snapshot: dict, assessment: dict) -> None:
    project = snapshot["project"]
    with st.container(key="project_summary"):
        details, companion = st.columns([2.2, 1], vertical_alignment="center")
        with details:
            eyebrow("CURRENT PROJECT")
            st.subheader(project["display_name"])
            if project["display_name"] != project["goal"]:
                st.caption(project["goal"])
            st.html(
                f'<span class="pg-chip {assessment["status"]}">{PROGRESS_LABELS[assessment["status"]]}</span>'
            )
            st.caption(
                f"{milestone_timing({'start_date': project.get('start_date'), 'due_date': project['deadline']})} · {len(snapshot['milestones'])} milestones"
            )
            level = project.get("milestone_detail", "auto")
            if level != "auto":
                st.caption(f"Milestone detail: {MILESTONE_LEVELS[level]['label']}")
            st.progress(
                assessment["percent_complete"] / 100,
                text=f"{assessment['completed_tasks']} of {assessment['total_tasks']} tasks complete",
            )
            if project["plan_source"] == "example":
                st.caption("Example project · your changes and focus sessions are saved normally.")
        with companion:
            active = workspace().active_focus()
            state = "focusing" if active and active["project_id"] == project["id"] else "idle"
            draw_pet(
                state, workspace().companion(project["id"]), preferences().get("room", "Inside")
            )


def manage_project(snapshot: dict, *, expanded=False) -> None:
    project = snapshot["project"]
    project_id = project["id"]
    with st.expander("Manage project · edit details, dates or delete", expanded=expanded):
        st.markdown("**Edit existing project**")
        st.caption(
            "Edit the saved project below, then save your changes. Completion, focus history and rewards are preserved. Changing the goal edits its description; it does not generate a new plan."
        )
        with st.form(f"project_dates_{project_id}"):
            title = st.text_input(
                "Project name",
                value=project["display_name"],
                key=f"edit_title_{project_id}",
                max_chars=100,
            )
            goal = st.text_area(
                "Project goal", value=project["goal"], key=f"edit_goal_{project_id}", max_chars=3000
            )
            project_start = st.date_input(
                "Project start date",
                value=date.fromisoformat(project["start_date"])
                if project.get("start_date")
                else None,
                key=f"edit_start_{project_id}",
            )
            deadline = st.date_input(
                "Project deadline",
                value=date.fromisoformat(project["deadline"]),
                key=f"edit_deadline_{project_id}",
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
                    start, end = st.columns(2)
                    phase_start = start.date_input(
                        f"Start · {phase['title']}",
                        value=date.fromisoformat(phase["start_date"])
                        if phase.get("start_date")
                        else None,
                        key=f"edit_phase_start_{project_id}_{phase['id']}",
                    )
                    phase_end = end.date_input(
                        f"End · {phase['title']}",
                        value=date.fromisoformat(phase["due_date"]),
                        key=f"edit_phase_end_{project_id}_{phase['id']}",
                    )
                    milestone_changes[phase["id"]] = {
                        "title": phase_title,
                        "rationale": rationale.strip() or None,
                        "start_date": phase_start,
                        "due_date": phase_end,
                    }
                    for task in snapshot["tasks"]:
                        if task["milestone_id"] == phase["id"]:
                            task_title = st.text_input(
                                "Task title",
                                value=task["title"],
                                key=f"edit_task_title_{project_id}_{task['id']}",
                            )
                            task_due = st.date_input(
                                f"Due · {task['title']}",
                                value=date.fromisoformat(task["due_date"]),
                                key=f"edit_task_due_{project_id}_{task['id']}",
                            )
                            task_changes[task["id"]] = {"title": task_title, "due_date": task_due}
            save = st.form_submit_button("Save project changes", type="primary")
        if save:
            try:
                workspace().update_project(
                    project_id,
                    title=title,
                    goal=goal,
                    start_date=project_start,
                    deadline=deadline,
                    milestone_changes=milestone_changes,
                    task_changes=task_changes,
                )
                notice("Project changes saved. Your progress and chat now use the updated project.")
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


def task_panel(snapshot: dict, all_tasks: bool = False) -> None:
    project_id = snapshot["project"]["id"]
    with st.container(key="task_panel"):
        eyebrow("ONE THING AT A TIME")
        st.subheader("Your tasks")
        choice = st.segmented_control(
            "Task filter",
            ["Open", "All", "Complete"],
            default="All" if all_tasks else "Open",
            key=f"task_filter_{project_id}",
            label_visibility="collapsed",
            required=True,
        )
        tasks = [
            t
            for t in snapshot["tasks"]
            if choice == "All" or (t["status"] == "done") == (choice == "Complete")
        ]
        milestone_names = {m["id"]: m["title"] for m in snapshot["milestones"]}
        if not tasks:
            st.caption("All clear. Enjoy your progress, or switch to All to review completed work.")
        for task in tasks:
            title, status, action = st.columns(
                [2.1, 1.1, 0.65], vertical_alignment="center", gap="small"
            )
            with title:
                st.write(task["title"])
                st.caption(
                    f"{milestone_names.get(task['milestone_id'], 'Milestone')} · {pretty_day(task['due_date'])}"
                )
            with status:
                status_key = f"task_status_{project_id}_{task['id']}"
                loaded_key = f"task_loaded_{project_id}_{task['id']}"
                if st.session_state.get(loaded_key) != task["status"]:
                    st.session_state[status_key] = task["status"]
                    st.session_state[loaded_key] = task["status"]
                selected = st.selectbox(
                    f"Status for {task['title']}",
                    list(STATUS_LABELS),
                    index=list(STATUS_LABELS).index(task["status"]),
                    format_func=STATUS_LABELS.get,
                    label_visibility="collapsed",
                    key=status_key,
                )
            with action:
                if st.button(
                    "Update",
                    key=f"update_{task['id']}",
                    help=f"Save the status for {task['title']}",
                    width="stretch",
                ):
                    try:
                        workspace().update_task(project_id, task["id"], selected)
                        notice(
                            "Task updated. Your progress and companion’s rewards are up to date."
                        )
                        st.rerun()
                    except (ValueError, KeyError, sqlite3.Error) as error:
                        display_error(error)
            st.divider()


@st.fragment(run_every=1)
def focus_panel(project_id: int) -> None:
    ws = workspace()
    snapshot = ws.snapshot(project_id)
    active = ws.active_focus()
    prefs = preferences()
    by_id = {t["id"]: t for t in snapshot["tasks"]}
    with st.container(key="focus_panel"):
        eyebrow("A LITTLE FOCUS GOES A LONG WAY")
        st.subheader("Time to focus")
        controls, pet = st.columns([1, 1.1], vertical_alignment="center")
        state = "idle"
        with controls:
            if active:
                if active["project_id"] != project_id:
                    st.info(
                        "A focus session is running in another project. Return to that project to end it."
                    )
                else:
                    state = "focusing"
                    elapsed = (
                        datetime.now(timezone.utc) - datetime.fromisoformat(active["started_at"])
                    ).total_seconds()
                    remaining = max(0, prefs["focus_minutes"] * 60 - int(elapsed))
                    st.html(f'<div class="pg-focus-clock">{duration(remaining)}</div>')
                    st.write(by_id[active["task_id"]]["title"])
                    if remaining == 0:
                        st.info(
                            "Focus target reached. End the session to save it; elapsed time continues until you do."
                        )
                    st.caption(
                        f"{duration(elapsed)} elapsed · {prefs['pet_name']} is building with you."
                    )
                    if st.button(
                        "End focus session",
                        type="primary",
                        key=f"end_focus_{active['token']}",
                        disabled=elapsed < 1,
                    ):
                        try:
                            session = ws.finish_focus(active["token"])
                            st.session_state.finished_session_id = session["id"]
                            notice(
                                f"Saved {duration(session['duration_seconds'])} of focus. Confirm task completion separately."
                            )
                            st.rerun()
                        except (ValueError, KeyError, sqlite3.Error) as error:
                            display_error(error)
            else:
                finished_id = st.session_state.get("finished_session_id")
                finished = next(
                    (s for s in snapshot["focus_sessions"] if s["id"] == finished_id), None
                )
                if finished:
                    state = "session_finished"
                    st.success(
                        f"Nice work. {duration(finished['duration_seconds'])} of focus saved."
                    )
                    st.caption("Your task stays open until you confirm it’s complete.")
                    if st.button("Back to idle", key=f"idle_{project_id}"):
                        st.session_state.pop("finished_session_id", None)
                        st.rerun()
                open_tasks = [t for t in snapshot["tasks"] if t["status"] != "done"]
                if open_tasks:
                    st.html(f'<div class="pg-focus-clock">{prefs["focus_minutes"]}:00</div>')
                    selected = st.selectbox(
                        "Task to focus on",
                        [t["id"] for t in open_tasks],
                        format_func=lambda value: by_id[value]["title"],
                        key=f"focus_task_{project_id}",
                    )
                    if st.button(
                        "Start focus session",
                        type="primary",
                        key=f"start_focus_{project_id}",
                        icon=":material/play_arrow:",
                    ):
                        try:
                            ws.start_focus(project_id, selected)
                            st.session_state.pop("finished_session_id", None)
                            st.rerun()
                        except (ValueError, KeyError, sqlite3.Error) as error:
                            display_error(error)
                else:
                    st.success("Every task is complete. Take a moment to enjoy what you’ve built.")
            st.caption("Ending a session saves time. Completing a task is a separate action.")
        with pet:
            draw_pet(state, ws.companion(project_id), prefs.get("room", "Inside"))
            st.caption(
                {
                    "idle": f"{prefs['pet_name']} is ready when you are.",
                    "focusing": "A little company while you focus.",
                    "session_finished": "One focused session. One step closer.",
                }[state]
            )


def saved_timeline(snapshot: dict, assessment: dict) -> None:
    with st.container(key="timeline_panel"):
        eyebrow("THE PATH AHEAD")
        st.subheader("Saved timeline")
        st.caption(assessment["reason"])
        for milestone in snapshot["milestones"]:
            tasks = [t for t in snapshot["tasks"] if t["milestone_id"] == milestone["id"]]
            completed = sum(t["status"] == "done" for t in tasks)
            st.markdown(f"**{escape(milestone['title'])}**")
            st.caption(f"{milestone_timing(milestone)} · {completed}/{len(tasks)} tasks complete")
            if milestone.get("rationale"):
                st.caption(milestone["rationale"])
            st.progress(completed / len(tasks) if tasks else 0)
            with st.expander(f"View steps · {milestone['title']}"):
                for task in tasks:
                    st.write(f"{STATUS_LABELS[task['status']]} · {task['title']}")
                    st.caption(pretty_day(task["due_date"]))


def focus_history(snapshot: dict) -> None:
    with st.expander(f"Saved focus sessions · {len(snapshot['focus_sessions'])}"):
        tasks = {t["id"]: t["title"] for t in snapshot["tasks"]}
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


def companion_page(project_id: int) -> None:
    ws = workspace()
    reward = ws.companion(project_id)
    prefs = preferences()
    with st.container(key="pet_panel"):
        eyebrow("A LITTLE PLACE TO CALL HOME")
        st.subheader(f"Meet {prefs['pet_name']}")
        room = st.segmented_control(
            "Your companion’s home",
            ["Inside", "Outside"],
            default=prefs.get("room", "Inside"),
            required=True,
            key=f"room_{project_id}",
        )
        if room != prefs.get("room", "Inside"):
            ws.save_settings({"room": room})
        active = ws.active_focus()
        state = "focusing" if active and active["project_id"] == project_id else "idle"
        if st.session_state.get("pet_play_until", 0) > datetime.now().timestamp():
            state = "session_finished" if state == "idle" else state
        draw_pet(state, reward, room)
        st.caption(
            f"{len(reward['earned_tasks'])} small steps celebrated · {len(reward['earned_milestones'])} milestones built together"
        )
        treats, ball, bed = st.columns(3)
        with treats:
            if st.button(
                f"Give a treat · {reward['treats']}", disabled=not reward["treats"], width="stretch"
            ):
                try:
                    ws.feed_pet(project_id)
                    st.session_state.pet_play_until = datetime.now().timestamp() + 15
                    notice(f"A little snack. A very happy {prefs['pet_name']}.")
                    st.rerun()
                except (ValueError, sqlite3.Error) as error:
                    display_error(error)
        with ball:
            if st.button(
                "Play ball" if reward["ball"] else "Ball · locked",
                disabled=not reward["ball"],
                width="stretch",
            ):
                st.session_state.pet_play_until = datetime.now().timestamp() + 15
                notice(f"{prefs['pet_name']} is ready for one more throw!")
                st.rerun()
        with bed:
            st.button(
                "Cozy bed · unlocked" if reward["bed"] else "Bed · locked",
                disabled=True,
                width="stretch",
            )
        st.caption(
            "First-time task completion earns a treat; two different tasks unlock a ball. Milestones add a bed and new parts of your home. Earned items stay with you."
        )


def settings_page() -> None:
    prefs = preferences()
    with st.container(key="goal_panel"):
        eyebrow("YOUR WORKSPACE, YOUR PACE")
        st.subheader("A companion that feels like yours")
        with st.form("preferences"):
            name = st.text_input("Companion name", prefs["pet_name"], max_chars=24)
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
        st.caption(f"Pawgress version {APP_VERSION} · streamed chat and existing-project editor")


def chat_panel(project_id: int | None) -> None:
    ws = workspace()
    with st.container(key="chat_panel"):
        eyebrow("YOUR PROJECT AGENT")
        st.subheader("Plan with Pawgress")
        st.caption("A clear next step, with a little company along the way.")
        conversation = st.container(height=380, border=False, key="chat_history", autoscroll=True)
        with conversation:
            history = ws.chat_history(project_id) if project_id else []
            if not history:
                with st.chat_message("assistant", avatar=str(ROOT / "assets" / "logo.png")):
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
                    avatar=str(ROOT / "assets" / "logo.png")
                    if message["role"] == "assistant"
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
                        with st.expander("How this answer was checked"):
                            st.json(message["activity"], expanded=False)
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
                    with st.chat_message("assistant", avatar=str(ROOT / "assets" / "logo.png")):
                        live_reply = st.empty()
                reply_parts = []
                last_render = [0.0]

                def show_token(text):
                    reply_parts.append(text)
                    now = time.monotonic()
                    if now - last_render[0] >= 0.08:
                        live_reply.markdown("".join(reply_parts) + " ▌")
                        last_render[0] = now

                with st.spinner("Replying with your saved project in mind…", show_time=True):
                    result = ask_project_agent(
                        str(project_id),
                        prompt + "\nResponse preference: " + style,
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


def sidebar(projects: list[dict]) -> int | None:
    if "pending_project" in st.session_state:
        st.session_state.project_picker = st.session_state.pop("pending_project")
        if st.session_state.project_picker is not None:
            st.session_state.pop("creating_project", None)
    if "pending_nav" in st.session_state:
        st.session_state.navigation = st.session_state.pop("pending_nav")
    lookup = {p["id"]: p for p in projects}
    options = [None, *lookup]
    if "project_picker" not in st.session_state:
        st.session_state.project_picker = projects[0]["id"] if projects else None
    if st.session_state.project_picker not in options:
        st.session_state.project_picker = None
    with st.sidebar:
        st.html(f'<div class="pg-brand"><img src="{asset("logo.png")}" alt="">pawgress</div>')
        st.radio(
            "Your space",
            ["Overview", "Timeline", "Edit project", "My companion", "Settings"],
            key="navigation",
            label_visibility="collapsed",
        )
        st.divider()
        eyebrow("YOUR PROJECTS")
        empty_label = (
            "Example preview"
            if not projects and not st.session_state.get("creating_project")
            else "New project"
        )
        selected = st.selectbox(
            "Project",
            options,
            format_func=lambda value: (
                empty_label if value is None else lookup[value]["display_name"]
            ),
            key="project_picker",
            placeholder=empty_label,
            disabled="draft" in st.session_state,
            label_visibility="collapsed",
        )
        if st.button(
            "New project",
            width="stretch",
            icon=":material/add:",
            disabled="draft" in st.session_state,
        ):
            st.session_state.creating_project = True
            st.session_state.pending_project = None
            st.session_state.pending_nav = "Overview"
            st.rerun()
        if st.button(
            "Edit selected project",
            width="stretch",
            icon=":material/edit:",
            disabled=selected is None or "draft" in st.session_state,
        ):
            st.session_state.pending_nav = "Edit project"
            st.rerun()
        active = workspace().active_focus()
        if active:
            st.caption("A focus session is running. Your timer survives page refreshes.")
            if selected != active["project_id"] and st.button("Return to focus"):
                st.session_state.pending_project = active["project_id"]
                st.session_state.pending_nav = "Overview"
                st.rerun()
        st.divider()
        st.caption("Little steps make a home.")
        st.caption("A project agent for your plans, progress and next steps.")
    return selected


def main() -> None:
    st.set_page_config(
        page_title="Pawgress · Your project agent",
        page_icon=str(ROOT / "assets" / "logo.png"),
        layout="wide",
        initial_sidebar_state="auto",
    )
    st.html(f"<style>{(ROOT / 'assets' / 'theme.css').read_text()}</style>")
    try:
        ws = workspace()
        projects = ws.list_projects()
        selected = sidebar(projects)
        navigation = st.session_state.navigation
        title = {
            "Overview": "Your next step, made clear.",
            "Timeline": "A clear path, with room to grow.",
            "Edit project": "Make this project work for you.",
            "My companion": "A little place to call home.",
            "Settings": "Your workspace, your pace.",
        }[navigation]
        eyebrow("YOUR WORKSPACE")
        st.title(title)
        st.caption("Your project agent for clear plans, focused work and steady progress.")
        if text := st.session_state.pop("notice", None):
            st.success(text)
        main_column, chat_column = st.columns([2.2, 1], gap="large")
        with main_column:
            if "draft" in st.session_state:
                review_plan()
            elif navigation == "Settings":
                settings_page()
            elif selected is None:
                if projects or st.session_state.get("creating_project"):
                    if not projects and st.button("Back to preview", icon=":material/arrow_back:"):
                        st.session_state.pop("creating_project", None)
                        st.rerun()
                    goal_form()
                else:
                    welcome_preview()
            else:
                snapshot = ws.snapshot(selected)
                manage_project(snapshot, expanded=navigation == "Edit project")
                assessment = ws.assessment(selected, as_of=local_today())
                if navigation == "Edit project":
                    st.caption(
                        "Your saved work stays in this project. Use Overview or Timeline to return after editing."
                    )
                elif navigation == "Overview":
                    project_summary(snapshot, assessment)
                    task_panel(snapshot)
                    focus_panel(selected)
                    saved_timeline(snapshot, assessment)
                    focus_history(snapshot)
                elif navigation == "Timeline":
                    saved_timeline(snapshot, assessment)
                    task_panel(snapshot, all_tasks=True)
                    focus_history(snapshot)
                else:
                    companion_page(selected)
                    saved_timeline(snapshot, assessment)
        with chat_column:
            chat_panel(selected)
    except (ValueError, KeyError, sqlite3.Error, ZoneInfoNotFoundError) as error:
        display_error(error)
        st.caption(
            "Your saved data has not been reset. Check your local database and configuration, then refresh."
        )


if __name__ == "__main__":
    main()
