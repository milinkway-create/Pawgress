"""Welcome, creation, project-pet selection and archive UI tests."""

import pytest

from tests.helpers import button, navigate, run_app
from tests.test_app import create_project
from ui_backend import Workspace


@pytest.fixture
def empty_workspace(tmp_path, monkeypatch):
    path = tmp_path / "welcome.sqlite3"
    monkeypatch.setenv("PAWGRESS_DB_PATH", str(path))
    return Workspace(path)


def test_welcome_has_three_routes_and_never_writes_a_project(empty_workspace):
    app = run_app(False)
    assert {"Create New Project", "Active Projects", "Archived Projects"} <= {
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
    assert not any(b.label == "Update" for b in app.button)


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
    assert not any(b.label == "Save project changes" for b in app.button)
    assert not app.chat_input
    navigate(app, "Coco's House")
    assert button(app, "Give a treat").disabled
