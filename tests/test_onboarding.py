"""Fresh downloads show the product without inventing saved work or model output."""

from datetime import date, timedelta
from pathlib import Path
import sqlite3

import pytest
from streamlit.testing.v1 import AppTest

import agent_demo.agent as agent
import planner
from ui_backend import Workspace


APP = Path(__file__).resolve().parents[1] / "app.py"


@pytest.fixture
def empty_workspace(monkeypatch, tmp_path):
    path = tmp_path / "fresh-install.sqlite3"
    monkeypatch.setenv("PAWGRESS_DB_PATH", str(path))
    monkeypatch.setenv("PAWGRESS_TIMEZONE", "America/Los_Angeles")

    def unexpected_model_call(*args, **kwargs):
        pytest.fail("Browsing the preview must not call the planner or chat model.")

    monkeypatch.setattr(planner, "generate_plan", unexpected_model_call)
    monkeypatch.setattr(agent, "ask_project_agent", unexpected_model_call)
    return Workspace(path)


def run_app():
    app = AppTest.from_file(APP, default_timeout=20).run()
    assert not app.exception
    return app


def button(app, label):
    return next(item for item in app.button if item.label == label)


def rendered_text(app):
    return "\n".join(
        str(item.value)
        for kind in ("markdown", "caption", "subheader", "info", "html")
        for item in app.get(kind)
    )


def test_fresh_install_preview_is_visible_offline_and_does_not_create_work(empty_workspace):
    app = run_app()
    saved_settings = empty_workspace.settings()
    for room in ("Inside", "Outside"):
        next(item for item in app.get("button_group") if item.key == "preview_room").set_value(room).run()
        assert not app.exception
        text = rendered_text(app)
        assert "Example preview" in text
        assert "Your tasks" in text
        assert "Timeline preview" in text
        assert 'data-pet-state="idle"' in text
        assert f'class="pg-scene {room.lower()}"' in text
        assert 'src="data:image/' in text
        assert app.chat_input[0].disabled
        assert all(item.disabled for item in app.button if item.label == "Start focus session")
        assert empty_workspace.list_projects() == []
        assert empty_workspace.active_focus() is None
        assert empty_workspace.settings() == saved_settings
        with sqlite3.connect(empty_workspace.path) as connection:
            for table in ("projects", "milestones", "tasks", "focus_sessions"):
                assert connection.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0] == 0
        app.run()
        assert not app.exception


def test_settings_and_new_project_remain_reachable_before_any_plan(empty_workspace):
    app = run_app()
    app.radio(key="navigation").set_value("Settings").run()
    assert not app.exception
    assert button(app, "Check model connection")
    assert "Example preview" not in rendered_text(app)

    button(app, "New project").click().run()
    assert not app.exception
    assert app.radio(key="navigation").value == "Overview"
    assert app.text_input(key="goal_title").value == ""
    assert app.text_area(key="goal_text").value == ""
    assert button(app, "Generate plan")
    assert empty_workspace.list_projects() == []
    button(app, "Back to preview").click().run()
    assert not app.exception
    assert "Example preview" in rendered_text(app)
    assert 'data-pet-state="idle"' in rendered_text(app)


def test_example_preview_keeps_existing_review_and_explicit_save_boundary(empty_workspace):
    app = run_app()
    button(app, "Explore with an example").click().run()
    assert not app.exception
    assert app.session_state.draft["source"] == "example"
    assert any("Example plan" in item.value for item in app.info)
    assert empty_workspace.list_projects() == []

    button(app, "Save plan").click().run()
    assert not app.exception
    assert any("check the confirmation" in item.value for item in app.warning)
    assert empty_workspace.list_projects() == []

    app.checkbox[0].check()
    button(app, "Save plan").click().run()
    assert not app.exception
    projects = empty_workspace.list_projects()
    assert len(projects) == 1
    assert projects[0]["plan_source"] == "example"
    snapshot = empty_workspace.snapshot(projects[0]["id"])
    assert len(snapshot["tasks"]) == 6
    assert snapshot["focus_sessions"] == []
    assert "Example preview" not in rendered_text(app)
    assert any(item.value == "Saved timeline" for item in app.subheader)


def test_new_browser_session_uses_saved_project_instead_of_preview(empty_workspace):
    due = (date.today() + timedelta(days=20)).isoformat()
    project_id = empty_workspace.save_plan(
        "Publish three finished case studies.", due,
        {"milestones": [{"title": "Publish the portfolio", "due_date": due,
                          "tasks": [{"title": "Write the case studies", "due_date": due}]}]},
        title="My actual portfolio", source="ai", draft_token="onboarding-existing-project",
    )
    before = empty_workspace.snapshot(project_id)
    app = run_app()
    assert app.selectbox(key="project_picker").value == project_id
    assert any(item.value == "My actual portfolio" for item in app.subheader)
    assert "Write the case studies" in rendered_text(app)
    assert "Example preview" not in rendered_text(app)
    assert not app.chat_input[0].disabled
    assert empty_workspace.snapshot(project_id) == before
    assert len(empty_workspace.list_projects()) == 1
