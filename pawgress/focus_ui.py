"""Focus timer controls, companion panel, and recorded-session history."""

from __future__ import annotations

import time
from dataclasses import dataclass
from datetime import datetime
from typing import Callable
from zoneinfo import ZoneInfo

import streamlit as st


@dataclass(frozen=True)
class FocusUIHooks:
    workspace: Callable
    preferences: Callable
    duration: Callable
    draw_pet: Callable
    save_focus_result: Callable
    start_focus: Callable
    toggle_focus: Callable
    end_focus: Callable


@st.fragment(run_every=1)
def render_live_focus_clock(project_id: int, hooks: FocusUIHooks) -> None:
    ws = hooks.workspace()
    active = ws.active_focus()
    with st.container(key="focus_clock_panel"):
        if active and active["project_id"] == project_id:
            elapsed = ws.focus_elapsed(active)
            remaining = max(0, hooks.preferences()["focus_minutes"] * 60 - int(elapsed))
            st.metric("Remaining focus time", hooks.duration(remaining))
            st.caption(
                f"{hooks.duration(elapsed)} active time · "
                f"{'Paused' if active.get('paused') else 'Running'}"
            )
            if remaining == 0:
                st.info(
                    "Target reached. End the session to save; active time continues until then."
                )
        else:
            st.caption("The countdown appears here after you start a focus session.")


def _render_focus_companion(project_id: int, hooks: FocusUIHooks) -> None:
    ws = hooks.workspace()
    snapshot = ws.snapshot(project_id)
    pet = snapshot["pet"]
    active = ws.active_focus()
    event = st.session_state.get(f"pet_event_{project_id}", {})
    event_active = event.get("until", 0) > time.time()
    task = next(
        (task for task in snapshot["tasks"] if active and task["id"] == active["task_id"]),
        None,
    )
    state = (
        event.get("kind", "session_finished")
        if event_active
        else "focusing"
        if active and active["project_id"] == project_id and not active.get("paused")
        else "idle"
    )
    with st.container(key="focus_pet_panel"):
        st.subheader(f"{pet['name']} is here")
        if active and active["project_id"] == project_id and task:
            st.caption(f"Your {pet['type']} companion is cheering you on with “{task['title']}”.")
        elif active and active["project_id"] == project_id:
            st.caption(f"{pet['name']} is taking a short break with you.")
        else:
            st.caption(
                f"Choose a task and start the timer. {pet['name']} will focus alongside you and celebrate saved work."
            )
        hooks.draw_pet(
            state,
            ws.companion(project_id),
            pet["room"],
            ws.pet_upgrades(project_id),
        )
        render_live_focus_clock(project_id, hooks)
        if event_active:
            st.success(event["message"])


def render_focus_panel(project_id: int, hooks: FocusUIHooks) -> None:
    """Keep the timer controls and named pet together in one focus workspace."""
    ws = hooks.workspace()
    snapshot = ws.snapshot(project_id)
    active = ws.active_focus()
    controls, companion = st.columns([1.08, 1], gap="medium")
    with controls:
        with st.container(key="focus_panel"):
            pet_name = snapshot["pet"]["name"]
            st.subheader(f"Focus with {pet_name}")
            st.info(
                "**How a focus session works**\n\n"
                "1. Choose a task; the saved session is linked to that task.\n"
                "2. Start the timer. The target is a countdown, not recorded time; it keeps counting "
                "after zero until you end the session.\n"
                "3. Pause or resume whenever you need. Paused time is excluded from the saved duration.\n"
                "4. End the session to save its actual active duration. Your pet celebrates, but the "
                "task is not marked complete automatically.\n"
                "5. Choose Leave unchanged, In Progress, or Completed, then save. The same task's "
                "Status field in the task list below updates to your choice.\n\n"
                "The timer keeps running if you navigate between project sections."
            )
            if active:
                if active["project_id"] != project_id:
                    st.info(
                        "A session is running in another project. Return there before starting another."
                    )
                else:
                    task = next(
                        task for task in snapshot["tasks"] if task["id"] == active["task_id"]
                    )
                    st.write(f"**Working on:** {task['title']}")
                    pause = "Resume focus" if active.get("paused") else "Pause focus"
                    buttons = st.columns(2)
                    buttons[0].button(
                        pause,
                        on_click=hooks.toggle_focus,
                        args=(project_id,),
                        help="Pause the timer or resume it without losing recorded time.",
                    )
                    buttons[1].button(
                        "End session",
                        disabled=ws.focus_elapsed(active) < 1,
                        on_click=hooks.end_focus,
                        args=(project_id,),
                        help="Save this focus session, then choose whether to update the task status.",
                    )
            else:
                finished = st.session_state.get("finished_focus")
                if error := st.session_state.pop("focus_start_error", None):
                    st.error(error)
                if finished and finished["project_id"] == project_id:
                    st.success(
                        f"Saved {hooks.duration(finished['seconds'])} of focused time. Pauses are excluded."
                    )
                    if error := st.session_state.pop("focus_result_error", None):
                        st.error(error)
                    st.radio(
                        "After this session",
                        ["Leave unchanged", "In Progress", "Completed"],
                        key="focus_finish_choice",
                        help="Choose what to save for the task; the timer does not change it automatically.",
                    )
                    st.button(
                        "Save session choice",
                        on_click=hooks.save_focus_result,
                        args=(project_id,),
                        help="Save your chosen task status after this focus session.",
                    )
                tasks = [
                    task
                    for task in snapshot["tasks"]
                    if task["status"] != "done" and not task.get("skipped")
                ]
                if tasks:
                    lookup = {task["id"]: task for task in tasks}
                    task_key = f"focus_task_{project_id}"
                    if st.session_state.get(task_key) not in lookup:
                        st.session_state[task_key] = tasks[0]["id"]
                    st.selectbox(
                        "Task to focus on",
                        list(lookup),
                        format_func=lambda task_id: lookup[task_id]["title"],
                        key=task_key,
                        help="Select the task this session will be recorded against.",
                    )
                    target = hooks.preferences()["focus_minutes"]
                    st.caption(f"Timer target: {target} minutes. Recorded focus time can differ.")
                    st.button(
                        "Start focus session",
                        type="primary",
                        on_click=hooks.start_focus,
                        args=(project_id,),
                        help="Start recording active focus time for the selected task.",
                    )
                else:
                    st.info("No unfinished tasks. Review completion below.")
    with companion:
        _render_focus_companion(project_id, hooks)


def render_focus_history(snapshot: dict, hooks: FocusUIHooks) -> None:
    sessions = snapshot["focus_sessions"]
    with st.expander(f"Saved focus sessions · {len(sessions)}"):
        tasks = {
            task["id"]: task["title"]
            for task in snapshot["tasks"] + snapshot.get("deleted_tasks", [])
        }
        if not sessions:
            st.caption("No focus sessions are recorded yet. Start one from the focus panel above.")
        else:
            timezone = hooks.preferences()["timezone"]
            st.caption("Recorded durations exclude pauses; the timer target is shown separately.")
            st.dataframe(
                [
                    {
                        "Task": tasks.get(session["task_id"], "Task"),
                        "Focus time": hooks.duration(session["duration_seconds"]),
                        "Ended": datetime.fromisoformat(session["ended_at"])
                        .astimezone(ZoneInfo(timezone))
                        .strftime("%b %d, %H:%M"),
                    }
                    for session in reversed(sessions)
                ],
                hide_index=True,
                width="stretch",
            )
