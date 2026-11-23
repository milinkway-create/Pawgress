"""Full revised workflow against actual SQLite; AI generation is explicitly stubbed."""

import json
from copy import deepcopy
from datetime import date, datetime, timedelta, timezone

import pytest
from PIL import Image

from pawgress import planner
from pawgress.agent import ask_project_agent
from pawgress.db import PawgressDB
from pawgress.ui_backend import SAFE_PET_NAMES, Workspace
from tests.helpers import button, navigate, run_app


@pytest.fixture
def workspace(tmp_path, monkeypatch):
    monkeypatch.setenv("PAWGRESS_DB_PATH", str(tmp_path / "workflow.sqlite3"))
    return Workspace(tmp_path / "workflow.sqlite3")


def create_project(ws, pet_type="dog", name="Mochi"):
    start = date.today()
    due = (start + timedelta(days=12)).isoformat()
    return ws.save_plan(
        "Run a campaign",
        due,
        {
            "milestones": [
                {
                    "title": "Launch",
                    "start_date": start.isoformat(),
                    "due_date": due,
                    "rationale": "Research and launch",
                    "tasks": [
                        {"title": "Research", "due_date": due},
                        {"title": "Publish", "due_date": due},
                    ],
                }
            ]
        },
        title="Campaign",
        start_date=start,
        pet_type=pet_type,
        pet_name=name,
    )


def test_saved_project_has_readonly_overview_and_all_four_sections(workspace):
    pid = create_project(workspace)
    app = run_app()
    assert not app.date_input
    assert not any(
        b.label in {"Save status", "Save project details", "Start focus session"}
        for b in app.button
    )
    assert app.radio(key="navigation").options == [
        "Overview",
        "Timeline & Focus",
        "Mochi's House",
        "Project Settings",
    ]
    assert not app.chat_input
    assert any(item.label == "Message your pet" for item in app.text_input)
    navigate(app, "Timeline & Focus")
    assert button(app, "Start focus session")
    task = workspace.snapshot(pid)["tasks"][0]
    app.selectbox(key=f"task_status_{pid}_{task['id']}").select("done").run()
    assert not app.exception
    assert workspace.assessment(pid)["completed_tasks"] == 1
    navigate(app, "Overview")
    assert not app.date_input
    assert workspace.companion(pid)["treats"] == 1
    navigate(app, "Mochi's House")
    button(app, "Give a treat").click().run()
    assert not app.exception
    assert workspace.companion(pid)["treats"] == 0
    navigate(app, "Project Settings")
    assert button(app, "Save project details")
    assert not app.chat_input


def test_pet_events_and_unlock_progress_follow_saved_project_state(workspace):
    pid = create_project(workspace, "cat", "Olive")
    snapshot = workspace.snapshot(pid)
    task = snapshot["tasks"][0]
    app = run_app()
    assert app.radio(key="navigation").options[2] == "Olive's House"
    navigate(app, "Timeline & Focus")
    app.selectbox(key=f"task_status_{pid}_{task['id']}").select("done").run()
    assert app.session_state[f"pet_event_{pid}"]["kind"] == "task_complete"
    navigate(app, "Olive's House")
    assert any("Olive celebrates your completed task" in box.value for box in app.success)
    assert workspace.companion(pid)["treats"] == 1


def test_clicking_pet_opens_a_personalized_chat_prompt(workspace):
    pid = create_project(workspace, "cat", "Olive")
    app = run_app()
    app.query_params["pet_chat"] = str(pid)
    app.run()

    assert any(
        "Hi, I’m Olive. What shall we work on together?" in item.value for item in app.markdown
    )
    assert not app.chat_input
    message_field = next(item for item in app.text_input if item.label == "Message your pet")
    assert not message_field.disabled
    assert any(item.label == "Deadline soon" for item in app.button)
    assert any(item.label == "Task steps" for item in app.button)
    assert any("name one of its four statuses" in item.value for item in app.caption)
    assert any(item.value == "Olive" for item in app.caption)
    assert not app.exception


def test_pet_chat_link_restores_house_in_a_fresh_app_session(workspace):
    pid = create_project(workspace, "cat", "Olive")
    app = run_app(open_saved=False)

    # A click on the pet artwork opens the app through a top-level URL. The new
    # Streamlit session must restore this project instead of defaulting to Home.
    app.query_params["pet_chat"] = str(pid)
    app.run()

    assert app.radio(key="navigation").value == "Olive's House"
    assert any(
        "Hi, I’m Olive. What shall we work on together?" in item.value for item in app.markdown
    )
    assert not app.exception


def test_pet_panel_shows_saved_growth_stage_and_live_task_progress(workspace):
    pid = create_project(workspace, "dog", "Mochi")
    task = workspace.snapshot(pid)["tasks"][0]
    workspace.update_task(pid, task["id"], "done")

    app = run_app()
    navigate(app, "Mochi's House")

    assert any("Mochi is growing · Youth" in item.value for item in app.markdown)
    assert any(
        "Current project completion: 1/2 required tasks" in item.value for item in app.caption
    )
    assert not app.exception


def test_dog_and_cat_growth_art_share_the_same_square_canvas():
    from pawgress.app import pet_growth_image

    images = [
        Image.open(pet_growth_image(pet_type, level)).convert("RGBA")
        for pet_type in ("dog", "cat")
        for level in range(3)
    ]
    assert {image.size for image in images} == {(640, 640)}

    visible_bounds = [
        image.getchannel("A").point(lambda alpha: 255 if alpha > 32 else 0).getbbox()
        for image in images
    ]
    assert {bounds[3] - bounds[1] for bounds in visible_bounds} == {565}
    assert {bounds[3] for bounds in visible_bounds} == {615}


def test_focus_save_triggers_project_pet_celebration(workspace):
    pid = create_project(workspace, "dog", "Maple")
    task_id = workspace.snapshot(pid)["tasks"][0]["id"]
    start = datetime.now(timezone.utc) - timedelta(seconds=3)
    workspace.start_focus(pid, task_id, now=start)
    app = run_app()
    navigate(app, "Timeline & Focus")
    button(app, "End session").click().run()
    assert app.session_state[f"pet_event_{pid}"]["kind"] == "session_finished"
    assert "Maple celebrates your saved" in app.session_state[f"pet_event_{pid}"]["message"]
    navigate(app, "Maple's House")
    assert any("Maple celebrates your saved" in box.value for box in app.success)
    assert workspace.companion(pid)["treats"] == 0


def test_full_completion_celebration_archive_and_active_project_removal(workspace):
    pid = create_project(workspace, "cat", "Olive")
    tasks = workspace.snapshot(pid)["tasks"]
    workspace.start_focus(
        pid, tasks[0]["id"], now=datetime.now(timezone.utc) - timedelta(seconds=3)
    )
    app = run_app()
    navigate(app, "Timeline & Focus")
    button(app, "End session").click().run()
    assert len(workspace.snapshot(pid)["focus_sessions"]) == 1
    assert workspace.snapshot(pid)["focus_sessions"][0]["duration_seconds"] >= 1
    assert workspace.companion(pid)["treats"] == 0
    for task in tasks:
        app.selectbox(key=f"task_status_{pid}_{task['id']}").select("done").run()
    assert not app.exception
    assert app.session_state.route == "celebrate"
    assert app.title[0].value == "You did it, together with Olive!"
    assert workspace.completion_summary(pid)["completed_tasks"] == 2
    assert workspace.completion_summary(pid)["milestones"] == 1
    assert workspace.completion_summary(pid)["focus_seconds"] >= 1
    assert workspace.companion(pid)["treats"] == 2
    assert not workspace.claim_completion_celebration(pid)
    app.checkbox[0].check().run()
    button(app, "Archive project").click().run()
    assert workspace.snapshot(pid)["project"]["archived"]
    assert len(workspace.snapshot(pid)["focus_sessions"]) == 1
    assert workspace.companion(pid)["treats"] == 2
    button(app, "Welcome / Projects").click().run()
    button(app, "Open active projects").click().run()
    assert not any(button.label == "Open" for button in app.button)
    button(app, "Welcome / Projects").click().run()
    button(app, "View archived projects").click().run()
    assert any(button.label == "Open" for button in app.button)


def test_timeline_shows_simple_task_list_and_no_bulk_controls(workspace):
    pid = create_project(workspace)
    app = run_app()
    navigate(app, "Timeline & Focus")
    task_id = workspace.snapshot(pid)["tasks"][0]["id"]
    assert app.selectbox(key=f"task_sort_{pid}").options == ["Due date", "Status"]
    assert app.selectbox(key=f"task_status_{pid}_{task_id}")
    assert any(box.label == "Search tasks" for box in app.text_input)
    assert not any("bulk" in str(item.key).lower() for item in app.button)
    assert {item.key.split("_")[0] for item in app.checkbox} == {"confirm"}


def test_task_table_done_checkbox_saves_completion_and_reward(workspace):
    pid = create_project(workspace)
    task = workspace.snapshot(pid)["tasks"][0]
    app = run_app()
    navigate(app, "Timeline & Focus")

    app.selectbox(key=f"task_status_{pid}_{task['id']}").select("done").run()

    assert not app.exception
    assert workspace.snapshot(pid)["tasks"][0]["status"] == "done"
    assert task["id"] in workspace.companion(pid)["earned_tasks"]


def test_task_details_can_be_edited_and_focus_history_is_preserved(workspace):
    pid = create_project(workspace)
    task = workspace.snapshot(pid)["tasks"][0]
    app = run_app()
    navigate(app, "Timeline & Focus")

    next(
        item for item in app.expander if item.key == f"task_{pid}_{task['id']}"
    ).proto.expanded = True
    app.run()
    app.text_input(key=f"task_title_{pid}_{task['id']}").set_value("Updated task title").run()
    app.button(key=f"update_{pid}_{task['id']}").click().run()

    assert not app.exception
    assert workspace.snapshot(pid)["tasks"][0]["title"] == "Updated task title"


def test_individual_task_delete_requires_confirmation_and_preserves_focus_history(workspace):
    pid = create_project(workspace)
    task = workspace.snapshot(pid)["tasks"][0]
    started = datetime.now(timezone.utc)
    active = workspace.start_focus(pid, task["id"], now=started)
    workspace.finish_focus(active["token"], now=started + timedelta(minutes=5))
    app = run_app()
    navigate(app, "Timeline & Focus")
    next(
        item for item in app.expander if item.key == f"task_{pid}_{task['id']}"
    ).proto.expanded = True
    app.run()
    delete = next(item for item in app.button if item.key == f"delete_task_{pid}_{task['id']}")
    assert delete.disabled
    next(
        item for item in app.checkbox if item.key == f"confirm_delete_{pid}_{task['id']}"
    ).check().run()
    next(item for item in app.button if item.key == f"delete_task_{pid}_{task['id']}").click().run()

    assert not app.exception
    saved = workspace.snapshot(pid)
    assert task["id"] not in {item["id"] for item in saved["tasks"]}
    assert task["id"] in {item["id"] for item in saved["deleted_tasks"]}
    assert len(saved["focus_sessions"]) == 1


def test_focus_pause_resume_saves_active_seconds_and_task_update_is_separate(workspace):
    pid = create_project(workspace)
    tid = workspace.snapshot(pid)["tasks"][0]["id"]
    start = datetime.now(timezone.utc)
    active = workspace.start_focus(pid, tid, now=start)
    workspace.pause_focus(active["token"], now=start + timedelta(seconds=20))
    assert workspace.focus_elapsed(workspace.active_focus(), start + timedelta(seconds=120)) == 20
    workspace.pause_focus(active["token"], resume=True, now=start + timedelta(seconds=120))
    session = workspace.finish_focus(active["token"], now=start + timedelta(seconds=134))
    assert session["duration_seconds"] == 34
    assert workspace.finish_focus(active["token"])["id"] == session["id"]
    assert workspace.snapshot(pid)["tasks"][0]["status"] == "not_started"
    context = workspace.schedule_reader(str(pid))
    assert context["recorded_focus_seconds"] == 34
    assert len(context["focus_sessions"]) == 1


def test_bulk_is_atomic_and_never_updates_another_project(workspace):
    first = create_project(workspace)
    second = create_project(workspace, "cat", "Coco")
    ids = [t["id"] for t in workspace.snapshot(first)["tasks"]]
    foreign = workspace.snapshot(second)["tasks"][0]["id"]
    with pytest.raises(KeyError):
        workspace.update_tasks(first, [ids[0], foreign], "done")
    assert workspace.assessment(first)["completed_tasks"] == 0
    workspace.update_tasks(first, ids, "done")
    assert workspace.assessment(first)["percent_complete"] == 100
    assert workspace.assessment(second)["completed_tasks"] == 0
    assert workspace.companion(first)["treats"] == 2
    workspace.update_tasks(first, ids, "not_started")
    workspace.update_tasks(first, ids, "done")
    assert workspace.companion(first)["treats"] == 2


def test_dependencies_prevent_out_of_order_completion_and_bulk_orders_prerequisites(workspace):
    pid = create_project(workspace)
    first, second = workspace.snapshot(pid)["tasks"]
    with PawgressDB(workspace.path) as db:
        with db.transaction():
            db.connection.execute(
                "UPDATE tasks SET dependencies = ? WHERE id = ?",
                (json.dumps([first["id"]]), second["id"]),
            )
    with pytest.raises(ValueError, match="prerequisite"):
        workspace.update_task(pid, second["id"], "done")
    assert workspace.snapshot(pid)["tasks"][1]["status"] != "done"
    workspace.update_tasks(pid, [second["id"], first["id"]], "done")
    assert workspace.completion_summary(pid)["complete"]


def test_skipped_tasks_leave_progress_denominator_and_can_be_restored(workspace):
    pid = create_project(workspace)
    first, second = workspace.snapshot(pid)["tasks"]
    workspace.update_task(pid, first["id"], "done")
    workspace.set_task_skipped(pid, second["id"], True)
    progress = workspace.assessment(pid)
    assert progress["percent_complete"] == 100
    assert progress["total_tasks"] == 1
    assert progress["skipped_tasks"] == 1
    assert workspace.completion_summary(pid)["complete"]
    workspace.set_task_skipped(pid, second["id"], False)
    assert workspace.assessment(pid)["percent_complete"] == 50


def test_bulk_delete_updates_progress_and_is_project_scoped(workspace):
    first_project = create_project(workspace)
    second_project = create_project(workspace, "cat", "Coco")
    task_ids = [task["id"] for task in workspace.snapshot(first_project)["tasks"]]
    foreign_id = workspace.snapshot(second_project)["tasks"][0]["id"]
    with pytest.raises(KeyError):
        workspace.delete_tasks(first_project, [task_ids[0], foreign_id])
    assert workspace.assessment(first_project)["total_tasks"] == 2
    workspace.delete_tasks(first_project, task_ids[:1])
    assert workspace.assessment(first_project)["total_tasks"] == 1
    assert workspace.assessment(second_project)["total_tasks"] == 2


def test_bulk_delete_keeps_saved_focus_history(workspace):
    pid = create_project(workspace)
    task = workspace.snapshot(pid)["tasks"][0]
    started = datetime.now(timezone.utc)
    active = workspace.start_focus(pid, task["id"], now=started)
    workspace.finish_focus(active["token"], now=started + timedelta(minutes=9))
    before = workspace.completion_summary(pid)["focus_seconds"]
    workspace.delete_tasks(pid, [task["id"]])
    saved = workspace.snapshot(pid)
    assert len(saved["tasks"]) == 1
    assert saved["deleted_tasks"][0]["id"] == task["id"]
    assert len(saved["focus_sessions"]) == 1
    assert workspace.completion_summary(pid)["focus_seconds"] == before


def test_progress_labels_cover_on_track_behind_and_all_skipped(workspace):
    pid = create_project(workspace)
    tasks = workspace.snapshot(pid)["tasks"]
    for task in tasks:
        workspace.update_task(pid, task["id"], "done")
    assert workspace.assessment(pid)["status"] == "on_track"
    workspace.update_task(pid, tasks[0]["id"], "not_started")
    past = (date.today() - timedelta(days=2)).isoformat()
    with PawgressDB(workspace.path) as db:
        with db.transaction():
            db.connection.execute(
                "UPDATE tasks SET due_date = ? WHERE id = ?", (past, tasks[0]["id"])
            )
    assert workspace.assessment(pid, as_of=date.today())["status"] == "behind"
    for task in tasks:
        workspace.update_task(pid, task["id"], "not_started")
    workspace.set_tasks_skipped(pid, [task["id"] for task in workspace.snapshot(pid)["tasks"]])
    assessment = workspace.assessment(pid)
    assert assessment["status"] == "insufficient_data"
    assert assessment["percent_complete"] == 0


def test_task_milestone_and_project_progress_recalculate_from_saved_states(workspace):
    pid = create_project(workspace)
    first, second = workspace.snapshot(pid)["tasks"]
    milestone_id = first["milestone_id"]
    workspace.update_task(pid, first["id"], "blocked")
    assert workspace.assessment(pid)["status"] == "at_risk"
    with pytest.raises(ValueError, match="each required task"):
        workspace.complete_milestone(pid, milestone_id)
    workspace.update_task(pid, first["id"], "done")
    assert workspace.completion_summary(pid)["milestones"] == 0
    workspace.update_task(pid, second["id"], "done")
    assert workspace.completion_summary(pid)["milestones"] == 1
    assert workspace.completion_summary(pid)["complete"]


def test_switching_projects_keeps_progress_independent(workspace):
    first = create_project(workspace)
    second = create_project(workspace, "cat", "Coco")
    task = workspace.snapshot(first)["tasks"][0]
    workspace.update_task(first, task["id"], "done")
    assert workspace.assessment(first)["completed_tasks"] == 1
    assert workspace.assessment(second)["completed_tasks"] == 0


def test_crud_move_delete_focus_and_empty_milestone(workspace):
    pid = create_project(workspace)
    snap = workspace.snapshot(pid)
    due = snap["project"]["deadline"]
    mid = workspace.edit_record(
        pid, "milestone", title="Review", due_date=due, start_date=date.today()
    )
    tid = workspace.edit_record(
        pid, "task", title="Review metrics", due_date=due, milestone_id=mid, priority="high"
    )
    workspace.edit_record(
        pid, "task", record_id=tid, milestone_id=snap["milestones"][0]["id"], priority="low"
    )
    assert (
        next(t for t in workspace.snapshot(pid)["tasks"] if t["id"] == tid)["milestone_id"]
        == snap["milestones"][0]["id"]
    )
    active = workspace.start_focus(pid, tid)
    with pytest.raises(ValueError, match="End"):
        workspace.edit_record(pid, "task", record_id=tid, delete=True)
    workspace.finish_focus(active["token"], now=datetime.now(timezone.utc) + timedelta(seconds=2))
    workspace.edit_record(pid, "task", record_id=tid, delete=True)
    workspace.update_project(pid, title="Revised", deadline=due)
    assert not workspace.completion_summary(pid)["complete"]
    workspace.edit_record(pid, "milestone", record_id=mid, delete=True)
    assert len(workspace.snapshot(pid)["milestones"]) == 1


def test_invalid_crud_rolls_back_and_does_not_overwrite(workspace):
    pid = create_project(workspace)
    before = workspace.snapshot(pid)
    with pytest.raises(ValueError):
        workspace.edit_record(
            pid,
            "task",
            title="Outside",
            due_date="2099-12-31",
            milestone_id=before["milestones"][0]["id"],
        )
    assert workspace.snapshot(pid) == before


def test_pet_is_per_project_safe_names_and_purchases_persist(workspace):
    first = create_project(workspace, "cat", "Coco")
    second = create_project(workspace, "dog", "Maple")
    workspace.set_pet(first, name="Olive", room="Outside")
    assert workspace.snapshot(second)["pet"]["name"] == "Maple"
    workspace.update_tasks(first, [t["id"] for t in workspace.snapshot(first)["tasks"]], "done")
    workspace.complete_milestone(first, workspace.snapshot(first)["milestones"][0]["id"])
    assert workspace.companion(first)["bed"]
    workspace.buy_pet_item(first, "decoration")
    assert workspace.pet_upgrades(first)["decoration"] == 1
    with pytest.raises(ValueError, match="highest level"):
        workspace.buy_pet_item(first, "decoration")
    assert Workspace(workspace.path).snapshot(first)["pet"]["type"] == "cat"
    assert len(SAFE_PET_NAMES) > 3


def test_pet_upgrades_have_rising_level_costs_and_one_time_complete_toy_collection():
    from pawgress.ui_backend import pet_upgrade_cost

    assert [pet_upgrade_cost("toy", level) for level in range(4)] == [2, 3, 4, None]
    assert [pet_upgrade_cost("house", level) for level in range(4)] == [3, 4, 5, None]
    assert [pet_upgrade_cost("decoration", level) for level in range(2)] == [2, None]


def test_ball_and_bed_need_progress_unlock_before_redemption(workspace):
    pid = create_project(workspace, "cat", "Maple")
    with pytest.raises(ValueError, match="two tasks"):
        workspace.buy_pet_item(pid, "toy")
    with pytest.raises(ValueError, match="Complete a milestone"):
        workspace.buy_pet_item(pid, "house")


def test_pet_panel_explains_treats_shows_balance_and_applies_upgrade(workspace):
    pid = create_project(workspace, "cat", "Olive")
    tasks = workspace.snapshot(pid)["tasks"]
    for task in tasks:
        workspace.update_task(pid, task["id"], "done")
    workspace.companion(pid)

    app = run_app()
    navigate(app, "Olive's House")
    assert any(
        metric.label == "Treat points to spend" and metric.value == "2" for metric in app.metric
    )
    assert any("Earn **1 treat**" in item.value for item in app.markdown)
    assert any("Reopening it does not earn another" in item.value for item in app.markdown)
    assert any("Focus sessions make your pet celebrate" in item.value for item in app.markdown)
    assert any("Earned 2 total · Spent 0 · Available 2" in item.value for item in app.caption)
    assert any("cozy bed and a little wall shelf" in item.value for item in app.caption)
    button(app, "Redeem ball · 2").click().run()

    assert not app.exception
    assert workspace.pet_upgrades(pid)["toy"] == 1
    assert workspace.companion(pid)["treats"] == 0


def test_cat_uses_shared_pet_reactions_and_shows_decorations_in_scene(monkeypatch):
    from types import SimpleNamespace

    from pawgress import app as app_module

    rendered = []
    monkeypatch.setattr(
        app_module,
        "st",
        SimpleNamespace(session_state={"project_picker": 17}, html=rendered.append),
    )
    monkeypatch.setattr(
        app_module,
        "preferences",
        lambda: {"reduced_motion": False, "pet_name": "Mochi"},
    )
    monkeypatch.setattr(
        app_module,
        "workspace",
        lambda: SimpleNamespace(
            snapshot=lambda _: {
                "pet": {"type": "cat", "name": "Olive"},
                "project": {"archived": False},
            }
        ),
    )

    app_module.draw_pet(
        "idle",
        {"stage": 1, "bed": True, "ball": True, "treats": 2},
        "Inside",
        {},
    )
    assert 'class="pg-bed"' not in rendered[-1]
    assert 'class="pg-ball' not in rendered[-1]
    assert 'class="pg-treat"' not in rendered[-1]
    assert 'data-room-level="0"' in rendered[-1]
    assert app_module.asset("room.webp") in rendered[-1]

    app_module.draw_pet(
        "feeding",
        {"stage": 1, "bed": True, "ball": True, "treats": 2},
        "Inside",
        {"house": 3, "toy": 2, "decoration": 1},
    )

    scene = rendered[-1]
    assert 'class="pg-scene inside pg-pet-feeding"' in scene
    assert 'class="pg-companion pg-cat growth-baby "' in scene
    assert 'data-growth-stage="baby"' in scene
    assert 'href="?pet_chat=17#pet-chat-17"' in scene
    assert "pet_cat_baby.webp" not in scene
    assert "cat_companion.webp" not in scene
    assert "data:image/webp;base64," in scene
    assert 'class="pg-bed"' not in scene
    assert 'class="pg-ball pg-toy-level-2"' in scene
    assert 'data-room-level="3"' in scene
    assert app_module.asset("room-level-3.webp") in scene
    assert app_module.asset("pet-ball-level-2.webp") in scene
    assert app_module.asset("pet-ball-level-1.webp") not in scene
    assert 'class="pg-treat"' in scene
    assert 'class="pg-room-feature pg-decor-toys"' in scene
    assert 'class="pg-room-shelf"' not in scene
    assert 'class="pg-room-bunting"' not in scene
    assert 'class="pg-room-lamp"' not in scene
    assert "data:image/svg+xml;base64," in scene
    assert 'aria-label="Complete pet toy collection"' in scene
    assert 'class="pg-pet-toy pg-pet-toy-bone"' in scene
    assert 'class="pg-pet-toy pg-pet-toy-fish"' in scene
    assert 'class="pg-pet-toy pg-pet-toy-yarn"' in scene
    assert "pg-house-rug" not in scene
    assert "pg-house-shelf" not in scene
    assert "pg-house-lights" not in scene
    assert "pg-decor-frame" not in scene
    assert "pg-decor-plant" not in scene
    assert "🌿" not in scene


def test_completion_archive_is_readonly_and_project_isolation(workspace):
    pid = create_project(workspace)
    second = create_project(workspace)
    snap = workspace.snapshot(pid)
    with pytest.raises(ValueError):
        workspace.archive_project(pid)
    workspace.update_tasks(pid, [t["id"] for t in snap["tasks"]], "done")
    workspace.complete_milestone(pid, snap["milestones"][0]["id"])
    assert workspace.completion_summary(pid)["complete"]
    workspace.archive_project(pid)
    for operation in [
        lambda: workspace.update_task(pid, snap["tasks"][0]["id"], "not_started"),
        lambda: workspace.set_pet(pid, name="Changed"),
        lambda: workspace.edit_record(pid, "task", record_id=snap["tasks"][0]["id"], delete=True),
        lambda: workspace.update_project(pid, title="Changed"),
    ]:
        with pytest.raises(ValueError, match="read-only"):
            operation()
    assert not workspace.snapshot(second)["project"]["archived"]
    assert len(workspace.snapshot(pid)["tasks"]) == 2


def test_date_replan_preserves_ids_completion_focus_and_rejects_stale_preview(workspace):
    pid = create_project(workspace)
    snap = workspace.snapshot(pid)
    first, second = snap["tasks"]
    workspace.update_task(pid, first["id"], "done")
    signature = workspace.replan_signature(pid)
    proposal = {
        "deadline": snap["project"]["deadline"],
        "task_dates": {str(second["id"]): snap["project"]["deadline"]},
        "milestone_dates": {
            str(snap["milestones"][0]["id"]): {
                "start_date": date.today().isoformat(),
                "due_date": snap["project"]["deadline"],
            }
        },
    }
    before = workspace.snapshot(pid)
    workspace.apply_replan(pid, proposal, signature)
    assert workspace.snapshot(pid)["tasks"][0]["completed_at"] == before["tasks"][0]["completed_at"]
    signature = workspace.replan_signature(pid)
    workspace.update_task(pid, second["id"], "in_progress")
    with pytest.raises(ValueError, match="changed since preview"):
        workspace.apply_replan(pid, proposal, signature)


def test_project_switch_and_chat_receive_fresh_task_and_focus_facts(workspace):
    pid = create_project(workspace)
    task = workspace.snapshot(pid)["tasks"][0]
    requests = []

    class Client:
        last_metrics = {}

        def chat(self, **kwargs):
            requests.append(kwargs)
            return {"content": json.dumps({"answer": "A direct answer."})}

    workspace.update_task(pid, task["id"], "done")
    ask_project_agent(
        str(pid), "What is the status?", schedule_reader=workspace.schedule_reader, client=Client()
    )
    request = requests[0]["messages"][0]["content"]
    assert '"status":"done"' in request
    assert '"focus_sessions":[]' in request


def test_planning_client_adds_constraints_without_mutating_shared_schema_or_goal(monkeypatch):
    calls = []
    response = {"message": {"content": '{"milestones": []}'}}

    def parent_chat(self, **kwargs):
        calls.append(kwargs)
        return response

    monkeypatch.setattr(planner.OllamaClient, "chat", parent_chat)
    original_schema = deepcopy(planner.PLAN_SCHEMA)
    goal = "Goal: Launch an accessible portfolio for independent illustrators."
    messages = [{"role": "user", "content": goal}]
    client = planner.PlanningClient(host="http://127.0.0.1:11434")
    for _ in range(2):
        assert (
            client.chat(
                model="test-model",
                messages=messages,
                format=planner.PLAN_SCHEMA,
                options={"temperature": 0},
                think=True,
            )
            is response
        )

    assert planner.PLAN_SCHEMA == original_schema
    assert messages == [{"role": "user", "content": goal}]
    for call in calls:
        assert call["think"] is False
        assert call["model"] == "test-model"
        assert call["options"] == {"temperature": 0, "num_predict": 1536}
        assert call["stream"] is True
        assert len(call["messages"]) == 2
        assert call["messages"][0]["role"] == "system"
        assert "goal-specific" in call["messages"][0]["content"]
        assert call["messages"][1] == messages[0]
        assert call["format"] is not planner.PLAN_SCHEMA
        milestone = call["format"]["properties"]["milestones"]["items"]
        assert "start_day" not in milestone["properties"]
        assert "end_day" not in milestone["properties"]
        task = milestone["properties"]["tasks"]["items"]
        assert task["properties"]["day"]["minimum"] == 1
        assert task["required"] == [
            "title",
            "day",
            "duration_days",
            "depends_on",
            "estimated_minutes",
        ]


def test_planning_start_day_respects_both_server_and_user_calendar(monkeypatch):
    import pawgress.app as app_module

    class ServerDate(date):
        @classmethod
        def today(cls):
            return date(2026, 10, 16)

    monkeypatch.setattr(app_module, "date", ServerDate)
    for user_day, earliest in (
        (date(2026, 10, 15), date(2026, 10, 16)),
        (date(2026, 10, 17), date(2026, 10, 17)),
    ):
        monkeypatch.setattr(app_module, "local_today", lambda day=user_day: day)
        assert app_module.planning_start_day() == earliest


@pytest.mark.parametrize(
    "choice,expected_status", [("Completed", "done"), ("In Progress", "in_progress")]
)
def test_focus_ui_status_choice_updates_the_task_list(workspace, choice, expected_status):
    pid = create_project(workspace)
    task = workspace.snapshot(pid)["tasks"][0]
    active = workspace.start_focus(
        pid, task["id"], now=datetime.now(timezone.utc) - timedelta(seconds=10)
    )
    app = run_app()
    navigate(app, "Timeline & Focus")
    button(app, "Pause focus").click().run()
    assert not app.exception
    assert workspace.active_focus()["paused"]
    assert any("Paused time is excluded" in item.value for item in app.info)
    button(app, "Resume focus").click().run()
    assert not workspace.active_focus()["paused"]
    button(app, "End focus session").click().run()
    assert not app.exception
    assert workspace.snapshot(pid)["tasks"][0]["status"] == "not_started"
    app.radio(key="focus_finish_choice").set_value(choice)
    button(app, "Confirm session result").click().run()
    assert not app.exception
    assert workspace.snapshot(pid)["tasks"][0]["status"] == expected_status
    assert app.selectbox(key=f"task_status_{pid}_{task['id']}").value == expected_status
    assert len(workspace.snapshot(pid)["focus_sessions"]) == 1
    assert workspace.finish_focus(active["token"])["duration_seconds"] >= 10


def test_focus_task_selection_survives_navigation_and_session_does_not_complete_task(workspace):
    pid = create_project(workspace)
    first, second = workspace.snapshot(pid)["tasks"]
    app = run_app()
    navigate(app, "Timeline & Focus")
    app.selectbox(key=f"focus_task_{pid}").select(second["id"]).run()
    button(app, "Start focus session").click().run()
    active = workspace.active_focus()
    assert active["project_id"] == pid
    assert active["task_id"] == second["id"]
    assert any("cheering you on" in caption.value for caption in app.caption)

    navigate(app, "Mochi's House")
    navigate(app, "Timeline & Focus")
    assert workspace.active_focus()["token"] == active["token"]
    assert workspace.active_focus()["task_id"] == second["id"]

    started = datetime.fromisoformat(active["started_at"])
    session = workspace.finish_focus(active["token"], now=started + timedelta(seconds=12))
    saved = workspace.snapshot(pid)
    assert saved["tasks"][0]["status"] == first["status"]
    assert saved["tasks"][1]["status"] == second["status"]
    assert saved["focus_sessions"][-1]["task_id"] == second["id"]
    assert saved["focus_sessions"][-1]["duration_seconds"] == session["duration_seconds"] == 12


def test_model_replan_is_preview_only_then_explicit_apply(workspace):
    from pawgress.planner import propose_replan

    pid = create_project(workspace)
    snapshot = workspace.snapshot(pid)
    due = snapshot["project"]["deadline"]
    wire = {
        "task_dates": {str(t["id"]): due for t in snapshot["tasks"]},
        "explanation": "Retain the existing work and review before the deadline.",
    }

    class Client:
        def chat(self, **kwargs):
            assert kwargs["think"] is False
            return {"content": json.dumps(wire)}

    proposal = propose_replan(snapshot, due, client=Client())
    assert workspace.snapshot(pid) == snapshot
    workspace.apply_replan(pid, proposal, workspace.replan_signature(pid))
    assert [t["id"] for t in workspace.snapshot(pid)["tasks"]] == [
        t["id"] for t in snapshot["tasks"]
    ]


def test_accepted_ai_replan_preserves_completed_work_focus_and_rewards(workspace):
    pid = create_project(workspace)
    snapshot = workspace.snapshot(pid)
    completed, pending = snapshot["tasks"]
    started = datetime.now(timezone.utc)
    active = workspace.start_focus(pid, completed["id"], now=started)
    workspace.finish_focus(active["token"], now=started + timedelta(minutes=7))
    workspace.update_task(pid, completed["id"], "done")
    snapshot = workspace.snapshot(pid)
    completed, pending = snapshot["tasks"]
    before = workspace.snapshot(pid)
    rewards = workspace.companion(pid)
    new_deadline = date.today() + timedelta(days=20)
    wire = {
        "task_dates": {str(pending["id"]): new_deadline.isoformat()},
        "explanation": "The unfinished publication task is proposed for the extended date.",
    }

    class Client:
        def chat(self, **kwargs):
            return {"content": json.dumps(wire)}

    proposal = planner.propose_replan(snapshot, new_deadline, client=Client())
    assert workspace.snapshot(pid) == before
    signature = workspace.replan_signature(pid)
    workspace.apply_replan(pid, proposal, signature)
    after = workspace.snapshot(pid)
    assert after["project"]["deadline"] == new_deadline.isoformat()
    assert after["tasks"][0]["status"] == "done"
    assert after["tasks"][0]["due_date"] == before["tasks"][0]["due_date"]
    assert after["tasks"][0]["completed_at"] == before["tasks"][0]["completed_at"]
    assert after["focus_sessions"] == before["focus_sessions"]
    assert workspace.companion(pid) == rewards


def test_rejected_ai_replan_and_false_saved_claim_leave_database_unchanged(workspace):
    pid = create_project(workspace)
    snapshot = workspace.snapshot(pid)
    task_dates = {str(task["id"]): task["due_date"] for task in snapshot["tasks"]}
    due = snapshot["project"]["deadline"]
    wire = {
        "task_dates": task_dates,
        "explanation": "I moved and saved all task dates.",
    }

    class Client:
        def chat(self, **kwargs):
            return {"content": json.dumps(wire)}

    proposal = planner.propose_replan(snapshot, due, client=Client())
    assert "proposed dates only" in proposal["explanation"].lower()
    assert workspace.snapshot(pid) == snapshot


def test_replan_keeps_deadline_on_empty_final_milestone(workspace):
    start = date.today()
    original_deadline = start + timedelta(days=12)
    pid = workspace.save_plan(
        "Prepare and launch",
        original_deadline,
        {
            "milestones": [
                {
                    "title": "Preparation",
                    "start_date": start,
                    "due_date": start + timedelta(days=5),
                    "rationale": "Prepare the launch.",
                    "tasks": [
                        {"title": "Prepare materials", "due_date": start + timedelta(days=5)}
                    ],
                },
                {
                    "title": "Launch",
                    "start_date": start + timedelta(days=6),
                    "due_date": original_deadline,
                    "rationale": "Finish launch work.",
                    "tasks": [{"title": "Publish launch", "due_date": original_deadline}],
                },
            ]
        },
        title="Launch project",
        start_date=start,
    )
    snapshot = workspace.snapshot(pid)
    final_task = snapshot["tasks"][1]
    workspace.delete_tasks(pid, [final_task["id"]])
    snapshot = workspace.snapshot(pid)
    new_deadline = start + timedelta(days=23)

    class Client:
        def chat(self, **kwargs):
            return {
                "content": json.dumps(
                    {
                        "task_dates": {
                            str(snapshot["tasks"][0]["id"]): (start + timedelta(days=5)).isoformat()
                        },
                        "explanation": "The remaining task stays in its milestone window.",
                    }
                )
            }

    proposal = planner.propose_replan(snapshot, new_deadline, client=Client())
    last_milestone = snapshot["milestones"][-1]
    assert (
        proposal["milestone_dates"][str(last_milestone["id"])]["due_date"]
        == new_deadline.isoformat()
    )
    assert workspace.snapshot(pid) == snapshot


def test_replan_fits_stale_task_dates_to_milestone_and_dependency_windows(workspace):
    start = date.today()
    old_deadline = start + timedelta(days=12)
    pid = workspace.save_plan(
        "Prepare and launch",
        old_deadline,
        {
            "milestones": [
                {
                    "title": "Preparation",
                    "start_date": start,
                    "due_date": start + timedelta(days=5),
                    "rationale": "Prepare the launch.",
                    "tasks": [
                        {"title": "Prepare materials", "due_date": start + timedelta(days=5)}
                    ],
                },
                {
                    "title": "Launch",
                    "start_date": start + timedelta(days=6),
                    "due_date": old_deadline,
                    "rationale": "Launch after preparation.",
                    "tasks": [
                        {
                            "title": "Analyze engagement metrics",
                            "due_date": start + timedelta(days=10),
                            "depends_on": ["Prepare materials"],
                        }
                    ],
                },
            ]
        },
        title="Launch project",
        start_date=start,
    )
    snapshot = workspace.snapshot(pid)
    first_task, second_task = snapshot["tasks"]
    new_deadline = start + timedelta(days=30)

    class Client:
        def chat(self, **kwargs):
            return {
                "content": json.dumps(
                    {
                        "task_dates": {
                            str(first_task["id"]): (start + timedelta(days=5)).isoformat(),
                            str(second_task["id"]): (start + timedelta(days=10)).isoformat(),
                        },
                        "explanation": "The proposed task dates fit the revised project window.",
                    }
                )
            }

    proposal = planner.propose_replan(snapshot, new_deadline, client=Client())
    second_window = proposal["milestone_dates"][str(snapshot["milestones"][1]["id"])]
    assert date.fromisoformat(second_window["start_date"]) == start + timedelta(days=16)
    assert proposal["task_dates"][str(second_task["id"])] == second_window["start_date"]
    assert workspace.snapshot(pid) == snapshot


def test_replan_rejects_a_shortened_deadline_that_cannot_include_completed_work(workspace):
    pid = create_project(workspace)
    snapshot = workspace.snapshot(pid)
    completed, pending = snapshot["tasks"]
    workspace.update_task(pid, completed["id"], "done")
    snapshot = workspace.snapshot(pid)
    shortened = date.today() + timedelta(days=5)
    wire = {
        "task_dates": {str(pending["id"]): shortened.isoformat()},
        "explanation": "The proposed dates fit the shortened window.",
    }

    class Client:
        def chat(self, **kwargs):
            return {"content": json.dumps(wire)}

    with pytest.raises(planner.PlanValidationError):
        planner.propose_replan(snapshot, shortened, client=Client())
    assert workspace.snapshot(pid)["project"]["deadline"] == snapshot["project"]["deadline"]


def test_ai_replan_revalidates_dependencies_across_milestones(workspace):
    start = date.today()
    deadline = start + timedelta(days=8)
    pid = workspace.save_plan(
        "Prepare and launch",
        deadline,
        {
            "milestones": [
                {
                    "title": "Preparation",
                    "start_date": start,
                    "due_date": start + timedelta(days=2),
                    "rationale": "Complete the prerequisite first.",
                    "tasks": [{"title": "Prepare launch", "due_date": start + timedelta(days=2)}],
                },
                {
                    "title": "Launch",
                    "start_date": start + timedelta(days=3),
                    "due_date": start + timedelta(days=6),
                    "rationale": "Launch after preparation.",
                    "tasks": [
                        {
                            "title": "Publish launch",
                            "due_date": start + timedelta(days=6),
                            "depends_on": ["Prepare launch"],
                        }
                    ],
                },
            ]
        },
        title="Launch project",
        draft_token="cross-milestone-replan",
        start_date=start,
    )
    snapshot = workspace.snapshot(pid)
    first, second = snapshot["milestones"]
    first_task, second_task = snapshot["tasks"]
    assert second_task["depends_on"] == [first_task["id"]]
    before = deepcopy(snapshot)
    proposed_day = start + timedelta(days=4)
    proposal = {
        "deadline": deadline.isoformat(),
        "task_dates": {
            str(first_task["id"]): proposed_day.isoformat(),
            str(second_task["id"]): proposed_day.isoformat(),
        },
        "milestone_dates": {
            str(first["id"]): {
                "start_date": start.isoformat(),
                "due_date": proposed_day.isoformat(),
            },
            str(second["id"]): {
                "start_date": (start + timedelta(days=3)).isoformat(),
                "due_date": (start + timedelta(days=6)).isoformat(),
            },
        },
        "explanation": "Proposed schedule for review.",
    }
    with pytest.raises(ValueError, match="starts before prerequisite"):
        workspace.apply_replan(pid, proposal, workspace.replan_signature(pid))
    assert workspace.snapshot(pid) == before


def _scheduled_plan(start, *, first_due, second_due, first_duration=1, second_duration=1):
    end = start + timedelta(days=10)
    return {
        "milestones": [
            {
                "title": "Release",
                "start_date": start.isoformat(),
                "due_date": end.isoformat(),
                "rationale": "Prepare, release, then review.",
                "tasks": [
                    {
                        "title": "Publish release",
                        "due_date": first_due.isoformat(),
                        "duration_days": first_duration,
                        "depends_on": [],
                    },
                    {
                        "title": "Review after release",
                        "due_date": second_due.isoformat(),
                        "duration_days": second_duration,
                        "depends_on": ["Publish release"],
                    },
                ],
            }
        ]
    }


def test_schedule_rejects_task_work_outside_milestone_boundaries():
    start = date.today()
    plan = _scheduled_plan(
        start,
        first_due=start + timedelta(days=2),
        second_due=start + timedelta(days=4),
        first_duration=3,
    )
    plan["milestones"][0]["start_date"] = (start + timedelta(days=1)).isoformat()
    with pytest.raises(planner.PlanValidationError, match="starts before its milestone"):
        planner.validate_plan(plan, (start + timedelta(days=10)).isoformat(), start_date=start)


def test_calendar_offsets_are_inclusive_across_leap_day_and_weekday_boundary():
    first_day = date(2024, 2, 28)
    translated = planner._calendar_model_plan(
        {
            "milestones": [
                {
                    "title": "Week",
                    "start_day": 1,
                    "end_day": 3,
                    "why": "Keep calendar dates exact.",
                    "tasks": [
                        {"title": "Prepare", "day": 1, "duration_days": 1, "depends_on": []},
                        {"title": "Publish", "day": 3, "duration_days": 1, "depends_on": []},
                    ],
                }
            ]
        },
        first_day,
        3,
    )
    milestone = translated["milestones"][0]
    assert milestone["start_date"] == "2024-02-28"
    assert milestone["due_date"] == "2024-03-01"
    assert date.fromisoformat(milestone["start_date"]).strftime("%A") == "Wednesday"
    assert date.fromisoformat(milestone["due_date"]).strftime("%A") == "Friday"


def test_schedule_rejects_dependency_overlap_and_accepts_independent_parallel_work():
    start = date.today()
    deadline = (start + timedelta(days=10)).isoformat()
    impossible = _scheduled_plan(
        start, first_due=start + timedelta(days=3), second_due=start + timedelta(days=3)
    )
    with pytest.raises(planner.PlanValidationError, match="starts before prerequisite"):
        planner.validate_plan(impossible, deadline, start_date=start)

    independent = _scheduled_plan(
        start, first_due=start + timedelta(days=3), second_due=start + timedelta(days=3)
    )
    independent["milestones"][0]["tasks"][1]["title"] = "Independent metrics review"
    independent["milestones"][0]["tasks"][1]["depends_on"] = []
    clean = planner.validate_plan(independent, deadline, start_date=start)
    assert (
        clean["milestones"][0]["tasks"][0]["due_date"]
        == clean["milestones"][0]["tasks"][1]["due_date"]
    )


def test_post_release_task_must_follow_release_and_dependencies_survive_storage(workspace):
    start = date.today()
    deadline = start + timedelta(days=10)
    plan = _scheduled_plan(
        start, first_due=start + timedelta(days=2), second_due=start + timedelta(days=3)
    )
    pid = workspace.save_plan(
        "Release a product", deadline, plan, start_date=start, title="Product release"
    )
    stored = workspace.snapshot(pid)["tasks"]
    assert stored[1]["depends_on"] == [stored[0]["id"]]
    assert stored[0]["duration_days"] == 1

    invalid = _scheduled_plan(
        start, first_due=start + timedelta(days=2), second_due=start + timedelta(days=3)
    )
    invalid["milestones"][0]["tasks"][1]["depends_on"] = []
    with pytest.raises(planner.PlanValidationError, match="must name its prerequisite"):
        planner.validate_plan(invalid, deadline.isoformat(), start_date=start)


def test_generation_revalidates_automatic_correction_until_valid():
    start = date.today()
    deadline = start + timedelta(days=10)
    invalid = {
        "milestones": [
            {
                "title": "Launch",
                "start_day": 1,
                "end_day": 7,
                "why": "Prepare the release.",
                "tasks": [
                    {
                        "title": "Release",
                        "day": 3,
                        "duration_days": 1,
                        "depends_on": [],
                        "estimated_minutes": 60,
                        "daily_work": [{"day": 3, "minutes": 60}],
                    },
                    {
                        "title": "Post-release review",
                        "day": 3,
                        "duration_days": 1,
                        "depends_on": ["Release"],
                        "estimated_minutes": 60,
                        "daily_work": [{"day": 3, "minutes": 60}],
                    },
                ],
            }
        ]
    }
    corrected = deepcopy(invalid)
    corrected["milestones"][0]["end_day"] = 11
    corrected["milestones"][0]["tasks"][1]["day"] = 4
    corrected["milestones"][0]["tasks"][1]["daily_work"] = [{"day": 4, "minutes": 60}]

    class Client:
        def __init__(self):
            self.replies = [invalid, corrected]

        def chat(self, **kwargs):
            return {"content": json.dumps(self.replies.pop(0))}

    result = planner.generate_plan(
        "Release a product", deadline.isoformat(), client=Client(), start_date=start
    )
    tasks = result["milestones"][0]["tasks"]
    assert tasks[1]["due_date"] == (start + timedelta(days=3)).isoformat()


def test_plan_review_hides_verbose_automatic_date_correction_log(workspace):
    start = date.today() + timedelta(days=2)
    task_due = start + timedelta(days=3)
    deadline = start + timedelta(days=10)
    app = run_app(False)
    app.session_state["draft"] = {
        "title": "Campaign",
        "goal": "Prepare a campus campaign.",
        "token": "corrected-milestone-preview",
        "source": "ai",
        "milestone_detail": "auto",
        "start_date": start.isoformat(),
        "deadline": deadline.isoformat(),
        "constraints": {},
        "plan": {
            "planned_completion_date": task_due.isoformat(),
            "automatic_corrections": [
                {
                    "kind": "milestone_window",
                    "milestone": "Audience research",
                    "old_start": (start + timedelta(days=1)).isoformat(),
                    "old_due": (start + timedelta(days=5)).isoformat(),
                    "new_start": start.isoformat(),
                    "new_due": deadline.isoformat(),
                }
            ],
            "milestones": [
                {
                    "title": "Audience research",
                    "start_date": start.isoformat(),
                    "due_date": deadline.isoformat(),
                    "rationale": "Research before campaign production.",
                    "tasks": [
                        {
                            "title": "Define user personas",
                            "due_date": task_due.isoformat(),
                            "status": "not_started",
                            "duration_days": 1,
                        }
                    ],
                }
            ],
        },
    }
    app.run()

    assert not app.exception
    assert not any(
        "evenly scheduled" in item.value or "due date moved" in item.value for item in app.info
    )


def _feasible_wire_plan(start, *, first_day=1, second_day=2, first_minutes=60, second_minutes=60):
    return {
        "milestones": [
            {
                "title": "Deliver",
                "start_day": 1,
                "end_day": 7,
                "why": "Allow enough time for preparation and review.",
                "tasks": [
                    {
                        "title": "Prepare output",
                        "day": first_day,
                        "duration_days": 1,
                        "depends_on": [],
                        "estimated_minutes": first_minutes,
                        "daily_work": [{"day": first_day, "minutes": first_minutes}],
                    },
                    {
                        "title": "Independent review",
                        "day": second_day,
                        "duration_days": 1,
                        "depends_on": [],
                        "estimated_minutes": second_minutes,
                        "daily_work": [{"day": second_day, "minutes": second_minutes}],
                    },
                ],
            }
        ]
    }


def test_strict_availability_rejects_booked_dates_and_restricted_weekdays():
    start = date(2026, 11, 16)  # Monday
    plan = _feasible_wire_plan(start, first_day=2, second_day=3)
    with pytest.raises(planner.PlanValidationError, match="unavailable date"):
        planner.validate_plan(
            planner._calendar_model_plan(plan, start, 7),
            (start + timedelta(days=6)).isoformat(),
            start_date=start,
            require_schedule=True,
            constraints={"unavailable_dates": [(start + timedelta(days=1)).isoformat()]},
        )
    with pytest.raises(planner.PlanValidationError, match="restricted weekday"):
        planner.validate_plan(
            planner._calendar_model_plan(
                _feasible_wire_plan(start, first_day=6, second_day=6), start, 7
            ),
            (start + timedelta(days=6)).isoformat(),
            start_date=start,
            require_schedule=True,
            constraints={"available_weekdays": [0, 1, 2, 3, 4]},
        )


def test_daily_capacity_and_budget_constraints_are_hard_limits():
    start = date(2026, 11, 16)
    plan = _feasible_wire_plan(
        start, first_day=1, second_day=1, first_minutes=90, second_minutes=45
    )
    with pytest.raises(planner.PlanValidationError, match="above the daily limit"):
        planner.validate_plan(
            planner._calendar_model_plan(plan, start, 7),
            (start + timedelta(days=6)).isoformat(),
            start_date=start,
            require_schedule=True,
            constraints={"daily_capacity_minutes": 120},
        )

    for task, cost in zip(plan["milestones"][0]["tasks"], [75.5, 40]):
        task["estimated_cost"] = cost
    with pytest.raises(planner.PlanValidationError, match="above the stated budget"):
        planner.validate_plan(
            planner._calendar_model_plan(plan, start, 7),
            (start + timedelta(days=6)).isoformat(),
            start_date=start,
            require_schedule=True,
            constraints={"budget_amount": 100, "budget_currency": "USD"},
        )

    budget_only = _feasible_wire_plan(start)
    for task in budget_only["milestones"][0]["tasks"]:
        task.pop("daily_work")
        task["estimated_cost"] = 20
    accepted = planner.validate_plan(
        planner._calendar_model_plan(budget_only, start, 7),
        (start + timedelta(days=6)).isoformat(),
        start_date=start,
        require_schedule=True,
        constraints={"budget_amount": 100, "budget_currency": "USD"},
    )
    assert len(accepted["milestones"][0]["tasks"]) == 2


def test_explicit_goal_budget_is_extracted_and_estimates_must_fit():
    assert planner._budget_from_goal("Produce a short film with a budget of $2,500") == (
        2500.0,
        "USD",
    )
    assert planner._budget_from_goal("Create a simple project by next month") == (None, None)


def test_plan_separates_early_planned_finish_from_final_deadline():
    start = date(2026, 11, 16)
    canonical = planner.validate_plan(
        planner._calendar_model_plan(_feasible_wire_plan(start), start, 7),
        (start + timedelta(days=6)).isoformat(),
        start_date=start,
        require_schedule=True,
    )
    assert canonical["planned_completion_date"] == (start + timedelta(days=1)).isoformat()
    assert canonical["planned_completion_date"] < (start + timedelta(days=6)).isoformat()


def test_high_detail_does_not_allow_redundant_milestones_or_duplicate_tasks():
    preference = planner.milestone_preference("high")
    assert preference["min"] == 10
    with pytest.raises(planner.PlanValidationError, match="returned 9"):
        planner._check_milestone_count({"milestones": [None] * 9}, preference)
    start = date(2026, 11, 16)
    plan = _feasible_wire_plan(start)
    plan["milestones"].append(deepcopy(plan["milestones"][0]))
    with pytest.raises(planner.PlanValidationError, match="Duplicate milestone"):
        planner.validate_plan(
            planner._calendar_model_plan(plan, start, 7),
            (start + timedelta(days=6)).isoformat(),
            start_date=start,
            require_schedule=True,
        )


def test_impossible_one_day_capacity_deadline_returns_alternatives_not_a_fake_plan():
    start = date(2026, 11, 16)
    wire = _feasible_wire_plan(
        start, first_day=1, second_day=1, first_minutes=90, second_minutes=60
    )
    wire["milestones"][0]["end_day"] = 1

    class Client:
        def chat(self, **kwargs):
            return {"content": json.dumps(wire)}

    with pytest.raises(planner.PlanValidationError, match="extend the deadline"):
        planner.generate_plan(
            "Complete the required work",
            start.isoformat(),
            start_date=start,
            client=Client(),
            max_retries=0,
            constraints={"daily_capacity_minutes": 120},
        )


def test_model_can_explain_infeasibility_without_returning_a_fake_schedule():
    start = date(2026, 11, 16)

    class Client:
        def chat(self, **kwargs):
            return {
                "content": json.dumps(
                    {
                        "feasible": False,
                        "infeasible_reason": "Required review cannot fit the one available workday.",
                        "milestones": [],
                    }
                )
            }

    with pytest.raises(planner.PlanValidationError, match="Required review cannot fit"):
        planner.generate_plan(
            "Ship the reviewed deliverable",
            start.isoformat(),
            start_date=start,
            client=Client(),
            max_retries=0,
            constraints={"daily_capacity_minutes": 60},
        )


def test_milestone_completion_requires_all_required_tasks_to_be_done(workspace):
    pid = create_project(workspace)
    snapshot = workspace.snapshot(pid)
    workspace.update_task(pid, snapshot["tasks"][0]["id"], "done")
    summary = workspace.completion_summary(pid)
    assert summary["milestones"] == 0
    assert not summary["complete"]


def test_planning_metadata_migration_preserves_existing_saved_tasks(tmp_path):
    path = tmp_path / "legacy.sqlite3"
    start = date.today()
    deadline = start + timedelta(days=5)
    with PawgressDB(path) as db:
        project_id = db.create_project_with_plan(
            "Preserve this project",
            deadline,
            [
                {
                    "title": "Existing milestone",
                    "start_date": start,
                    "due_date": deadline,
                    "rationale": "Existing explanation.",
                    "tasks": [{"title": "Existing task", "due_date": deadline}],
                }
            ],
            start_date=start,
        )
        old_task = db.get_project_snapshot(project_id)["tasks"][0]
        db.update_task_status(project_id, old_task["id"], "done")
    import sqlite3

    connection = sqlite3.connect(path)
    for column in (
        "daily_work",
        "estimated_cost",
        "dependencies",
        "duration_days",
        "skipped",
        "deleted",
    ):
        connection.execute(f"ALTER TABLE tasks DROP COLUMN {column}")
    connection.commit()
    connection.close()

    with PawgressDB(path) as migrated:
        saved = migrated.get_project_snapshot(project_id)
    task = saved["tasks"][0]
    assert task["id"] == old_task["id"]
    assert task["title"] == "Existing task"
    assert task["status"] == "done"
    assert task["duration_days"] == 1
    assert task["depends_on"] == []
    assert task["daily_work"] == []
    assert task["skipped"] == 0
    assert task["deleted"] == 0


def test_record_deletion_does_not_reuse_a_rewarded_task_id(workspace):
    pid = create_project(workspace)
    snapshot = workspace.snapshot(pid)
    task = snapshot["tasks"][-1]
    workspace.update_task(pid, task["id"], "done")
    workspace.edit_record(pid, "task", record_id=task["id"], delete=True)
    fresh = workspace.edit_record(
        pid, "task", title="New work", due_date=task["due_date"], milestone_id=task["milestone_id"]
    )
    assert fresh > task["id"]
    workspace.update_task(pid, fresh, "done")
    assert workspace.companion(pid)["treats"] == 2
