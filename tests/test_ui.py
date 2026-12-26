"""The app itself, clicked through without a browser."""
import pytest
from streamlit.testing.v1 import AppTest

import config
from tests.conftest import FINAL_PROMPT, ROOT


@pytest.fixture
def app(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "PROJECTS_DIR", tmp_path / "projects")
    monkeypatch.setattr(config, "EXPORTS_DIR", tmp_path / "exports")
    monkeypatch.setenv("AI_MODE", "offline")
    at = AppTest.from_file(str(ROOT / "app.py"), default_timeout=60).run()
    return at


def press(at, label):
    b = next(b for b in at.button if b.label == label)
    b.click().run()
    assert not at.exception, at.exception
    return at


def test_whole_journey(app, tmp_path):
    at = press(app, "Create a dashboard")
    press(at, "Sales orders")
    press(at, "Continue")
    at.text_area(key="prompt_box").set_value(FINAL_PROMPT).run()
    press(at, "Create the plan")
    assert at.session_state.step == 2 and len(at.session_state.spec.charts) == 3
    press(at, "Preview dashboard")
    at.chat_input[0].set_value("move slicers to the left").run()
    assert not at.exception and at.session_state.spec.layout.slicer_position == "left"
    press(at, "Undo")
    assert at.session_state.spec.layout.slicer_position == "top"
    press(at, "Export to Power BI")
    press(at, "Generate Power BI project")
    assert list((tmp_path / "exports").rglob("*.pbip"))


def test_automatic_mode_and_plan_edits(app):
    at = press(app, "Create a dashboard")
    press(at, "HR employees")
    press(at, "Continue")
    press(at, "Generate Dashboard Automatically")
    spec = at.session_state.spec
    n = len(spec.charts)
    press(at, "Remove chart")
    assert len(at.session_state.spec.charts) == n - 1
    press(at, "Undo")
    assert len(at.session_state.spec.charts) == n
