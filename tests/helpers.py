"""Shared Streamlit interaction helpers; model calls are controlled by each test."""

from pathlib import Path

from streamlit.testing.v1 import AppTest

APP = Path(__file__).resolve().parents[1] / "app.py"


def run_app():
    app = AppTest.from_file(APP, default_timeout=20).run()
    assert not app.exception
    return app


def button(app, label):
    return next(item for item in app.button if item.label == label)
