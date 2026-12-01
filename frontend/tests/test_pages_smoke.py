"""UI smoke test: sign in as each demo role and render every page it can access.

Requires a running backend with seeded demo data:
    KNOWSPHERE_API_URL=http://localhost:8000 DEMO_PASSWORD=... pytest frontend/tests
Skipped automatically when the backend or DEMO_PASSWORD is unavailable.
"""
from __future__ import annotations

import os
from pathlib import Path

import pytest
import requests

APP = str(Path(__file__).resolve().parents[1] / "app.py")
API_URL = os.environ.get("KNOWSPHERE_API_URL", "http://127.0.0.1:8000")
PASSWORD = os.environ.get("DEMO_PASSWORD")

ALL_PAGES = ["overview", "assistant", "documents", "collections", "search", "employees", "teams",
             "analytics", "usage", "activity", "settings"]
ROLE_PAGES = {
    "admin@novacrest-demo.example.com": ALL_PAGES,
    "hr@novacrest-demo.example.com": [p for p in ALL_PAGES if p != "activity"],
    "employee@novacrest-demo.example.com": ["overview", "assistant", "documents", "collections", "search", "settings"],
}


def _backend_up() -> bool:
    try:
        return requests.get(f"{API_URL}/health", timeout=2).json()["status"] == "ok"
    except Exception:
        return False


pytestmark = pytest.mark.skipif(not (PASSWORD and _backend_up()),
                                reason="needs running backend + DEMO_PASSWORD")


def _app():
    from streamlit.testing.v1 import AppTest

    return AppTest.from_file(APP, default_timeout=60)


def _assert_clean(at, where: str) -> None:
    assert not at.exception, f"{where}: {[e.value for e in at.exception]}"
    errors = [e.value for e in at.error]
    assert not errors, f"{where}: {errors}"


def test_login_screen_renders():
    at = _app().run()
    _assert_clean(at, "login")
    assert any("Sign in" in b.label for b in at.button)


@pytest.mark.parametrize("email", list(ROLE_PAGES))
def test_role_can_render_its_pages(email):
    at = _app().run()
    at.text_input[0].input(email)
    at.text_input[1].input(PASSWORD)
    next(b for b in at.button if b.label == "Sign in").click()
    at.run()
    _assert_clean(at, f"{email} after login")
    assert at.session_state["auth"]["user"]["email"] == email
    for page in ROLE_PAGES[email]:
        at.switch_page(f"pages/{page}.py").run()
        _assert_clean(at, f"{email} -> {page}")


def test_employee_cannot_reach_admin_pages():
    at = _app().run()
    at.text_input[0].input("employee@novacrest-demo.example.com")
    at.text_input[1].input(PASSWORD)
    next(b for b in at.button if b.label == "Sign in").click()
    at.run()
    perms = at.session_state["auth"]["permissions"]
    assert "members.read" not in perms and "audit.view" not in perms
