"""KnowSphere AI - Streamlit frontend entry point.

Run:  streamlit run frontend/app.py
"""
from __future__ import annotations

from pathlib import Path

import streamlit as st

st.set_page_config(page_title="KnowSphere AI", page_icon="🔮", layout="wide",
                   initial_sidebar_state="expanded")

from layouts.auth import render_auth  # noqa: E402
from layouts.sidebar import render_user_panel  # noqa: E402
from utils import state  # noqa: E402

HERE = Path(__file__).resolve().parent
st.logo(str(HERE / "assets" / "logo.svg"), icon_image=str(HERE / "assets" / "icon.svg"), size="large")
st.markdown(f"<style>{(HERE / 'styles' / 'theme.css').read_text(encoding='utf-8')}</style>",
            unsafe_allow_html=True)


def page(file: str, title: str, icon: str, default: bool = False) -> st.Page:
    return st.Page(str(HERE / "pages" / file), title=title, icon=icon, default=default)


def build_navigation() -> dict[str, list[st.Page]]:
    """Pages depend on permissions. The backend enforces the same rules - hiding
    a page is only a convenience, never the security boundary."""
    nav: dict[str, list[st.Page]] = {}
    if state.org():
        nav["Workspace"] = [
            page("overview.py", "Overview", ":material/dashboard:", default=True),
            page("assistant.py", "AI Assistant", ":material/forum:"),
        ]
        nav["Knowledge"] = [
            page("documents.py", "Documents", ":material/description:"),
            page("collections.py", "Collections", ":material/folder_special:"),
            page("search.py", "Semantic Search", ":material/manage_search:"),
        ]
        people = []
        if state.can("members.read"):
            people += [page("employees.py", "Employees", ":material/group:"),
                       page("teams.py", "Teams", ":material/workspaces:")]
        if people:
            nav["People"] = people
        insights = []
        if state.can("analytics.view"):
            insights.append(page("analytics.py", "Analytics", ":material/monitoring:"))
        if state.can("usage.view"):
            insights.append(page("usage.py", "AI Usage", ":material/token:"))
        if state.can("audit.view"):
            insights.append(page("activity.py", "Activity Logs", ":material/history:"))
        if insights:
            nav["Insights"] = insights
    if state.is_super_admin():
        nav["Platform"] = [page("admin.py", "Platform Admin", ":material/admin_panel_settings:",
                                default=not state.org())]
    nav.setdefault("Account", []).append(page("settings.py", "Settings", ":material/settings:"))
    return nav


if not state.is_authenticated():
    # Always route through st.navigation so the pages/ folder is never auto-exposed.
    st.navigation([st.Page(render_auth, title="Sign in", icon=":material/login:")], position="hidden").run()
else:
    navigation = st.navigation(build_navigation(), position="sidebar")
    render_user_panel()
    state.show_flashes()
    navigation.run()
