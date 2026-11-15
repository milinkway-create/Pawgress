"""Welcome, creation, project-pet selection and archive UI tests."""

import pytest

from pawgress.ui_backend import Workspace
from tests.helpers import button, navigate, run_app
from tests.test_app import create_project


@pytest.fixture
def empty_workspace(tmp_path, monkeypatch):
    path = tmp_path / "welcome.sqlite3"
    monkeypatch.setenv("PAWGRESS_DB_PATH", str(path))
    return Workspace(path)


def test_welcome_has_three_routes_and_never_writes_a_project(empty_workspace):
    app = run_app(False)
    assert {"New project", "Open active projects", "View archived projects"} <= {
        b.label for b in app.button
    }
    assert not empty_workspace.list_projects()
    button(app, "Create New Project").click().run()
    assert not app.exception
    assert app.selectbox(key="setup_pet_type").value == "dog"
    button(app, "Suggest another name").click().run()
    assert not app.exception
    button(app, "Home").click().run()
    button(app, "Archived Projects").click().run()
    assert not app.exception


def test_welcome_board_shows_instructions_and_both_companion_images(empty_workspace):
    app = run_app(False)

    assert any("one paw-step at a time" in item.value for item in app.subheader)
    assert any("Create a project and choose a dog or cat." in item.value for item in app.markdown)
    assert any(
        "Choose your companion when you start a project." in item.value for item in app.caption
    )
    assert len(app.image) == 2
    assert not any(item.label == "How to use Pawgress" for item in app.expander)
    assert not app.exception


def test_active_projects_use_compact_cards_and_open_the_correct_project(empty_workspace):
    first = create_project(empty_workspace)
    second = create_project(empty_workspace, "cat", "Olive")
    empty_workspace.update_project(second, title="Winter campaign")
    app = run_app(False)

    button(app, "Open active projects").click().run()

    assert not app.exception
    assert {item.value for item in app.subheader} >= {"Campaign", "Winter campaign"}
    assert app.button(key=f"open_{first}").label == "Open"
    assert app.button(key=f"open_{second}").label == "Open"
    assert any("Open a project to continue your work." in item.value for item in app.caption)


def test_new_project_date_controls_keep_selected_calendar_days(empty_workspace):
    from datetime import date, timedelta

    app = run_app(False)
    button(app, "New project").click().run()
    assert not any(item.label == "Availability and resource limits" for item in app.expander)
    intended_start = date.today() + timedelta(days=2)
    intended_deadline = intended_start + timedelta(days=18)
    app.date_input(key="goal_start").set_value(intended_start)
    app.date_input(key="goal_deadline").set_value(intended_deadline)
    button(app, "Generate plan").click().run()
    assert not app.exception
    assert app.date_input(key="goal_start").value == intended_start
    assert app.date_input(key="goal_deadline").value == intended_deadline
    assert app.date_input(key="goal_start").format == "YYYY-MM-DD"
    assert app.date_input(key="goal_deadline").format == "YYYY-MM-DD"
    assert not empty_workspace.list_projects()


def test_example_still_requires_review_and_saves_project_pet(empty_workspace):
    app = run_app(False)
    button(app, "Create New Project").click().run()
    app.selectbox(key="setup_pet_type").select("cat")
    app.text_input(key="setup_pet_name").set_value("Olive")
    # Example is explicitly labelled and has no model call.
    button(app, "Explore with an example").click().run()
    assert not empty_workspace.list_projects()
    button(app, "Save plan").click().run()
    assert not empty_workspace.list_projects()
    app.checkbox[0].check()
    button(app, "Save plan").click().run()
    assert not app.exception
    assert len(empty_workspace.list_projects()) == 1
    assert empty_workspace.snapshot(empty_workspace.list_projects()[0]["id"])["pet"] == {
        "type": "cat",
        "name": "Olive",
        "room": "Inside",
    }
    assert not any(b.label == "Save status" for b in app.button)


def test_archive_ui_preserves_summary_and_disables_edits(empty_workspace):
    pid = create_project(empty_workspace, "cat", "Coco")
    tasks = empty_workspace.snapshot(pid)["tasks"]
    empty_workspace.update_tasks(pid, [task["id"] for task in tasks], "done")
    empty_workspace.complete_milestone(pid, empty_workspace.snapshot(pid)["milestones"][0]["id"])
    app = run_app()
    button(app, "View completion summary").click().run()
    assert not app.exception
    app.checkbox[0].check().run()
    button(app, "Archive project").click().run()
    assert not app.exception
    assert empty_workspace.snapshot(pid)["project"]["archived"]
    button(app, "Open project").click().run()
    navigate(app, "Project Settings")
    assert not any(b.label == "Save project details" for b in app.button)
    assert not app.chat_input
    navigate(app, "Coco's House")
    assert button(app, "Give a treat").disabled
