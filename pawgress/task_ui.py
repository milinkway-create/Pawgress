"""Simple task list with individual editing, status, and deletion controls."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Callable

import streamlit as st


@dataclass(frozen=True)
class TaskUIHooks:
    workspace: Callable
    local_today: Callable
    pretty_day: Callable
    status_labels: dict
    progress_labels: dict
    save_task_status: Callable
    save_task_edit: Callable
    save_task_delete: Callable


def _clear_filters(project_id: int) -> None:
    st.session_state[f"task_search_{project_id}"] = ""
    st.session_state[f"task_sort_{project_id}"] = "Due date"


@st.fragment
def render_execution_tasks(project_id: int, hooks: TaskUIHooks) -> None:
    snapshot = hooks.workspace().snapshot(project_id)
    tasks, milestones = snapshot["tasks"], snapshot["milestones"]
    milestone_names = {milestone["id"]: milestone["title"] for milestone in milestones}
    labels = hooks.status_labels

    st.subheader("Tasks and milestones")
    st.caption("Edit or delete tasks individually. Set each task's status and due date here.")
    if error := st.session_state.pop("task_update_error", None):
        st.error(error)

    controls = st.columns([2.4, 1, 0.8], gap="small")
    query = (
        controls[0]
        .text_input(
            "Search tasks",
            placeholder="Search tasks…",
            key=f"task_search_{project_id}",
            help="Find a task by its name or milestone.",
        )
        .casefold()
        .strip()
    )
    sort_by = controls[1].selectbox(
        "Sort by",
        ["Due date", "Status"],
        key=f"task_sort_{project_id}",
        help="Order tasks by deadline or current status.",
    )
    controls[2].button(
        "Clear search",
        key=f"clear_task_filters_{project_id}",
        on_click=_clear_filters,
        args=(project_id,),
        width="stretch",
    )

    filtered = [
        task
        for task in tasks
        if query == ""
        or query in task["title"].casefold()
        or query in milestone_names[task["milestone_id"]].casefold()
    ]
    status_order = {"not_started": 0, "in_progress": 1, "blocked": 2, "done": 3}
    filtered.sort(
        key=lambda task: (
            (task["due_date"], status_order[task["status"]])
            if sort_by == "Due date"
            else (status_order[task["status"]], task["due_date"])
        )
    )

    header = st.columns([3.2, 1.5, 1.1, 1.2], gap="small")
    for column, title in zip(header, ("TASK", "MILESTONE", "DUE DATE", "STATUS")):
        column.caption(title)

    if not filtered:
        st.info("No tasks match your search.")
    for task in filtered:
        task_id = task["id"]
        row = st.columns([3.2, 1.5, 1.1, 1.2], gap="small")
        with row[0]:
            with st.expander(task["title"], expanded=False, key=f"task_{project_id}_{task_id}"):
                st.text_input(
                    "Task name", value=task["title"], key=f"task_title_{project_id}_{task_id}"
                )
                st.date_input(
                    "Due date",
                    value=date.fromisoformat(task["due_date"]),
                    key=f"task_due_{project_id}_{task_id}",
                )
                st.button(
                    "Save changes",
                    key=f"update_{project_id}_{task_id}",
                    on_click=hooks.save_task_edit,
                    args=(project_id, task_id),
                )
                st.selectbox(
                    "Status",
                    list(labels),
                    index=list(labels).index(task["status"]),
                    format_func=labels.get,
                    key=f"task_status_{project_id}_{task_id}",
                    on_change=hooks.save_task_status,
                    args=(project_id, task_id),
                    help="Choose To do, In progress, Blocked, or Complete.",
                )
                confirm = st.checkbox(
                    "Confirm delete",
                    key=f"confirm_delete_{project_id}_{task_id}",
                    help="Deleting hides this task from the active list; its recorded focus history is preserved.",
                )
                st.button(
                    "Delete task",
                    key=f"delete_task_{project_id}_{task_id}",
                    disabled=not confirm,
                    on_click=hooks.save_task_delete,
                    args=(project_id, task_id),
                )
        row[1].write(milestone_names[task["milestone_id"]])
        row[2].write(hooks.pretty_day(task["due_date"]))
        row[3].write(labels[task["status"]])
        st.divider()

    assessment = hooks.workspace().assessment(project_id, as_of=hooks.local_today())
    st.write(
        f"**Updated progress: {assessment['percent_complete']}% · "
        f"{hooks.progress_labels[assessment['status']]}**"
    )
    st.caption(assessment["reason"])
