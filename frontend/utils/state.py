"""Session-state helpers for the authenticated user."""
from __future__ import annotations

import streamlit as st

ROLE_LABELS = {
    "company_admin": "Company Admin",
    "hr_manager": "HR Manager",
    "employee": "Employee",
    None: "Platform",
}


def session() -> dict | None:
    return st.session_state.get("auth")


def is_authenticated() -> bool:
    return session() is not None


def user() -> dict:
    return session()["user"]


def org() -> dict | None:
    return session().get("organization")


def role() -> str | None:
    return session().get("role")


def role_label(value: str | None = None) -> str:
    return ROLE_LABELS.get(value if value is not None else role(), value or "—")


def can(permission: str) -> bool:
    s = session()
    return bool(s) and permission in s.get("permissions", [])


def is_super_admin() -> bool:
    s = session()
    return bool(s) and s["user"].get("is_super_admin", False)


def flash(message: str, kind: str = "success") -> None:
    """Queue a toast to show after the next rerun."""
    st.session_state.setdefault("_flash", []).append((message, kind))


def show_flashes() -> None:
    icons = {"success": "✅", "error": "⚠️", "info": "ℹ️"}
    for message, kind in st.session_state.pop("_flash", []):
        st.toast(message, icon=icons.get(kind, "ℹ️"))
