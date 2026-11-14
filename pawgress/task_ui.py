"""Spreadsheet-style task list, filters, and bulk controls."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from hashlib import sha1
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
    save_task_done: Callable
    save_task_skipped: Callable
    save_bulk_update: Callable
    save_bulk_delete: Callable
    save_bulk_skip: Callable


def _selection_key(project_id: int, task_id: int) -> str:
    return f"bulk_select_{project_id}_{task_id}"


def _sync_selection(project_id: int, task_id: int, visible_ids: list[int], all_key: str) -> None:
    selected = set(st.session_state.get(f"bulk_ids_{project_id}", []))
    if st.session_state.get(_selection_key(project_id, task_id), False):
        selected.add(task_id)
    else:
        selected.discard(task_id)
    st.session_state[f"bulk_ids_{project_id}"] = sorted(selected)
    st.session_state[all_key] = bool(visible_ids) and all(
        visible_id in selected for visible_id in visible_ids
    )


def _select_visible(project_id: int, task_ids: list[int], key: str) -> None:
    selected = set(st.session_state.get(f"bulk_ids_{project_id}", []))
    choose = bool(st.session_state.get(key))
    for task_id in task_ids:
        st.session_state[_selection_key(project_id, task_id)] = choose
        if choose:
            selected.add(task_id)
        else:
            selected.discard(task_id)
    st.session_state[f"bulk_ids_{project_id}"] = sorted(selected)


def _clear_filters(project_id: int) -> None:
    defaults = {
        f"task_search_{project_id}": "",
        f"task_status_filter_{project_id}": "all",
        f"task_milestone_filter_{project_id}": "all",
        f"task_deadline_filter_{project_id}": "Any date",
        f"task_sort_{project_id}": "Due date",
        f"show_skipped_{project_id}": False,
    }
    st.session_state.update(defaults)


def _clear_selection(project_id: int, task_ids: list[int]) -> None:
    for task_id in task_ids:
        st.session_state[_selection_key(project_id, task_id)] = False
    for key in tuple(st.session_state):
        if key.startswith(f"bulk_select_all_{project_id}_"):
            st.session_state[key] = False
    st.session_state[f"bulk_ids_{project_id}"] = []


@st.fragment
def render_execution_tasks(project_id: int, hooks: TaskUIHooks) -> None:
    ws = hooks.workspace()
    snapshot = ws.snapshot(project_id)
    tasks, phases = snapshot["tasks"], snapshot["milestones"]
    names = {m["id"]: m["title"] for m in phases}
    status_labels = hooks.status_labels
    st.subheader("Tasks and milestones")
    st.caption(
        "Search or filter the rows, choose a sort order, and expand a task title for details. "
        "Select rows for bulk actions; check Done to save one task as complete."
    )
    if error := st.session_state.pop("task_update_error", None):
        st.error(error)

    toolbar = st.columns([2.3, 1, 1.3, 1.15, 1.05, 0.95], gap="small")
    search = toolbar[0].text_input(
        "Search task titles",
        placeholder="Search tasks…",
        key=f"task_search_{project_id}",
        label_visibility="collapsed",
        help="Search task names and milestone names.",
    )
    status = toolbar[1].selectbox(
        "Filter status",
        ["all", *status_labels],
        key=f"task_status_filter_{project_id}",
        format_func=lambda value: "All statuses" if value == "all" else status_labels[value],
        label_visibility="collapsed",
        help="Show tasks with one saved status.",
    )
    milestone = toolbar[2].selectbox(
        "Filter milestone",
        ["all", *names],
        key=f"task_milestone_filter_{project_id}",
        format_func=lambda value: "All milestones" if value == "all" else names[value],
        label_visibility="collapsed",
        help="Show tasks from one milestone.",
    )
    due_filter = toolbar[3].selectbox(
        "Filter deadline",
        ["Any date", "Today", "Next 7 days", "Overdue"],
        key=f"task_deadline_filter_{project_id}",
        label_visibility="collapsed",
        help="Filter by due-date window.",
    )
    order = toolbar[4].selectbox(
        "Sort tasks",
        ["Due date", "Priority", "Status"],
        key=f"task_sort_{project_id}",
        label_visibility="collapsed",
        help="Sort the table by due date, priority, or status.",
    )
    toolbar[5].button(
        "Clear filters",
        key=f"clear_task_filters_{project_id}",
        on_click=_clear_filters,
        args=(project_id,),
        help="Restore the full task list and default sort.",
        width="stretch",
    )
    show_unnecessary = st.checkbox(
        "Show unnecessary tasks",
        key=f"show_skipped_{project_id}",
        help="Unnecessary tasks are hidden from progress totals but remain saved.",
    )
    today = hooks.local_today()
    query = search.casefold().strip()

    def visible(task):
        days = (date.fromisoformat(task["due_date"]) - today).days
        matches_query = (
            not query
            or query in task["title"].casefold()
            or query in names[task["milestone_id"]].casefold()
        )
        return (
            matches_query
            and (status == "all" or task["status"] == status)
            and (show_unnecessary or not task.get("skipped"))
            and (milestone == "all" or task["milestone_id"] == milestone)
            and (
                due_filter == "Any date"
                or (due_filter == "Today" and days == 0)
                or (due_filter == "Next 7 days" and 0 <= days <= 7)
                or (due_filter == "Overdue" and days < 0 and task["status"] != "done")
            )
        )

    filtered = [task for task in tasks if visible(task)]
    priority_rank = {"high": 0, "normal": 1, "low": 2}
    status_rank = {"blocked": 0, "in_progress": 1, "not_started": 2, "done": 3}
    filtered.sort(
        key=lambda task: (
            priority_rank[snapshot["priorities"].get(str(task["id"]), "normal")]
            if order == "Priority"
            else status_rank[task["status"]]
            if order == "Status"
            else task["due_date"],
            task["due_date"],
            task["id"],
        )
    )

    table_header = st.columns([0.42, 3.0, 1.2, 0.9, 0.9, 1.0, 0.55], gap="small")
    visible_ids = [task["id"] for task in filtered]
    signature = sha1(",".join(map(str, visible_ids)).encode()).hexdigest()[:10]
    all_key = f"bulk_select_all_{project_id}_{signature}"
    selected_ids = set(st.session_state.get(f"bulk_ids_{project_id}", []))
    all_selected = bool(visible_ids) and all(task_id in selected_ids for task_id in visible_ids)
    table_header[0].checkbox(
        "Select all visible tasks",
        key=all_key,
        value=all_selected,
        on_change=_select_visible,
        args=(project_id, visible_ids, all_key),
        label_visibility="collapsed",
        help="Select or clear every task currently shown.",
    )
    for column, label in zip(
        table_header[1:], ["TASK", "MILESTONE", "DUE DATE", "PRIORITY", "STATUS", "DONE"]
    ):
        column.caption(label)

    if not filtered:
        st.info("No tasks match these filters.")
    for task in filtered:
        task_id = task["id"]
        row = st.columns([0.42, 3.0, 1.2, 0.9, 0.9, 1.0, 0.55], gap="small")
        row[0].checkbox(
            f"Select {task['title']} for bulk actions",
            key=_selection_key(project_id, task_id),
            value=task_id in selected_ids,
            on_change=_sync_selection,
            args=(project_id, task_id, visible_ids, all_key),
            label_visibility="collapsed",
            help="Select this row for a bulk update, skip, or delete.",
        )
        with row[1]:
            with st.expander(task["title"], expanded=False):
                deps = [
                    next((other["title"] for other in tasks if other["id"] == dep), f"task {dep}")
                    for dep in task.get("depends_on", [])
                ]
                st.caption(
                    f"{names[task['milestone_id']]} · Due {hooks.pretty_day(task['due_date'])} · "
                    f"Priority: {snapshot['priorities'].get(str(task_id), 'normal')}"
                    + (" · Prerequisites: " + ", ".join(deps) if deps else "")
                )
                with st.form(f"task_form_{task_id}"):
                    left, right = st.columns([3, 1], vertical_alignment="bottom")
                    left.selectbox(
                        "Status",
                        list(status_labels),
                        index=list(status_labels).index(task["status"]),
                        format_func=status_labels.get,
                        key=f"task_status_{project_id}_{task_id}",
                        help="Choose To do, In progress, Blocked, or Complete.",
                    )
                    right.form_submit_button(
                        "Save status",
                        key=f"update_{task_id}",
                        on_click=hooks.save_task_status,
                        args=(project_id, task_id),
                        width="stretch",
                    )
                st.checkbox(
                    "Mark unnecessary (excluded from progress)",
                    value=bool(task.get("skipped")),
                    key=f"task_skipped_{project_id}_{task_id}",
                    on_change=hooks.save_task_skipped,
                    args=(project_id, task_id),
                    help="Keep the task in history while excluding it from completion totals.",
                )
        row[2].write(names[task["milestone_id"]])
        row[3].write(hooks.pretty_day(task["due_date"]))
        row[4].write(snapshot["priorities"].get(str(task_id), "normal").title())
        row[5].write(status_labels[task["status"]])
        row[6].checkbox(
            f"Mark {task['title']} complete",
            value=task["status"] == "done",
            key=f"task_done_{project_id}_{task_id}",
            on_change=hooks.save_task_done,
            args=(project_id, task_id),
            disabled=bool(task.get("skipped")),
            label_visibility="collapsed",
            help="Check to complete this task now; unchecking restores it to In progress.",
        )
        st.divider()

    ids = sorted(st.session_state.get(f"bulk_ids_{project_id}", []))
    with st.expander(f"Bulk actions · {len(ids)} selected", expanded=bool(ids)):
        st.caption(
            "Select rows above, then choose one action. Selection is kept if you change filters; "
            "confirm before updating or deleting tasks."
        )
        st.button(
            "Clear selection",
            key=f"clear_bulk_selection_{project_id}",
            on_click=_clear_selection,
            args=(project_id, [task["id"] for task in tasks]),
            disabled=not ids,
            help="Uncheck all selected task rows.",
        )
        new_status = st.selectbox(
            "Status for selected tasks",
            list(status_labels),
            format_func=status_labels.get,
            key=f"bulk_status_{project_id}",
            help="Apply the chosen status to every selected task.",
        )
        st.caption(f"{len(ids)} selected task(s) will be changed.")
        confirm = st.checkbox(
            f"Confirm updating these {len(ids)} selected tasks.",
            key=f"bulk_confirm_{project_id}_{','.join(map(str, ids))}_{new_status}",
        )
        st.button(
            "Apply bulk update",
            disabled=not ids or not confirm,
            on_click=hooks.save_bulk_update,
            args=(project_id,),
            help="Save the selected status for all checked rows.",
        )
        delete_confirm = st.checkbox(
            f"Confirm removing these {len(ids)} tasks from the active project. Saved task and focus history will be retained.",
            key=f"bulk_delete_confirm_{project_id}_{','.join(map(str, ids))}",
        )
        st.button(
            "Delete selected tasks",
            disabled=not ids or not delete_confirm,
            on_click=hooks.save_bulk_delete,
            args=(project_id,),
            help="Remove the selected tasks after confirmation.",
        )
        skip_confirm = st.checkbox(
            f"Confirm marking these {len(ids)} selected tasks unnecessary.",
            key=f"bulk_skip_confirm_{project_id}_{','.join(map(str, ids))}",
        )
        st.button(
            "Mark selected unnecessary",
            disabled=not ids or not skip_confirm,
            on_click=hooks.save_bulk_skip,
            args=(project_id,),
            help="Keep the selected tasks in history but exclude them from progress.",
        )
    st.caption(
        "Skipped tasks remain saved but leave the progress denominator. Deleted tasks and their linked focus records are removed. Completed tasks count toward progress; blocked tasks remain unfinished and can block dependent tasks."
    )
    mid = (
        st.selectbox("Milestone to complete", list(names), format_func=names.get) if names else None
    )
    count = (
        sum(task["milestone_id"] == mid and not task.get("skipped") for task in tasks)
        if mid is not None
        else 0
    )
    confirmed = st.checkbox(
        f"Confirm that all {count} required tasks in this milestone are complete.",
        key=f"milestone_confirm_{project_id}_{mid}",
    )
    if st.button(
        "Confirm milestone completion",
        disabled=not count or not confirmed,
        help="Save milestone completion only after every required task is done.",
    ):
        try:
            ws.complete_milestone(project_id, mid)
            st.success("Milestone completion verified from saved task states.")
        except ValueError as error:
            st.error(str(error))
    assessment = ws.assessment(project_id, as_of=today)
    st.write(
        f"**Updated progress: {assessment['percent_complete']}% · "
        f"{hooks.progress_labels[assessment['status']]}**"
    )
    st.caption(assessment["reason"])
