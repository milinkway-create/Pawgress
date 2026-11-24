"""Shared interaction helpers that open projects through the new welcome flow."""

import os
from pathlib import Path

from streamlit.testing.v1 import AppTest

from pawgress.ui_backend import Workspace

APP = Path(__file__).resolve().parents[1] / "app.py"


def run_app(open_saved=True):
    app = AppTest.from_file(APP, default_timeout=20).run()
    assert not app.exception
    path = os.environ.get("PAWGRESS_DB_PATH")
    if open_saved and path and Workspace(path).list_projects():
        next(b for b in app.button if b.label == "Open active projects").click().run()
        opens = [b for b in app.button if b.label == "Open"]
        if opens:
            opens[0].click().run()
    assert not app.exception
    return app


def navigate(app, section):
    app.radio(key="navigation").set_value(section).run()
    assert not app.exception
    return app


def send_chat(app, text):
    fields = list(app.text_input) + list(app.text_area)
    field = next(item for item in fields if item.label == "Message your pet")
    pet_name = next(
        item.label.removeprefix("Send to ")
        for item in app.button
        if item.label.startswith("Send to ")
    )
    field.set_value(text)
    next(item for item in app.button if item.label == f"Send to {pet_name}").click().run()
    assert not app.exception


def button(app, label):
    if label in {"New project", "Create New Project"}:
        next(b for b in app.button if b.label == "Welcome / Projects").click().run()
        label = "New project"
    if label == "Explore with an example" and not any(b.label == label for b in app.button):
        button(app, "New project").click().run()
    if label == "Edit selected project":
        navigate(app, "Project Settings")
        # The settings page itself is the explicit edit entry.
        return next(b for b in app.button if b.label == "Save project details")
    if label == "Back to idle":
        label = "Save session choice"
    if label == "Confirm session result":
        label = "Save session choice"
    if label == "End focus session":
        label = "End session"
    if label == "Return to focus":
        label = "Return to active focus"
    if label == "Home":
        label = "Welcome / Projects"
    if label == "Archived Projects":
        label = "View archived projects"
    if label == "Active Projects":
        label = "Open active projects"
    if label == "Open project":
        label = "Open"
    if label == "Save project changes":
        label = "Save project details"
    return next(item for item in app.button if item.label == label)
