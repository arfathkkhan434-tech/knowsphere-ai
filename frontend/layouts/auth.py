"""Unauthenticated screens: sign in, create organization, accept invitation, reset password."""
from __future__ import annotations

import streamlit as st

from components.ui import call
from services import api_client as api


def _hero() -> None:
    st.markdown(
        """<div class="ks-auth-hero"><div class="ks-logo">K</div>
             <h1>KnowSphere AI</h1>
             <p>Ask questions. Get answers grounded in your organization's documents.</p></div>""",
        unsafe_allow_html=True,
    )


def _sign_in_tab() -> None:
    with st.form("login"):
        email = st.text_input("Work email", placeholder="you@company.com")
        password = st.text_input("Password", type="password")
        slug = st.text_input("Organization ID (optional)", placeholder="e.g. novacrest-demo",
                             help="Only needed if you belong to several organizations.")
        if st.form_submit_button("Sign in", type="primary", width="stretch"):
            if not email or not password:
                st.error("Enter your email and password.")
                return
            data = call(api.post, "/auth/login", auth=False,
                        json={"email": email.strip(), "password": password, "organization_slug": slug.strip() or None})
            if data:
                api.store_session(data)
                st.rerun()


def _register_tab() -> None:
    st.caption("Create a new organization workspace. You become its Company Admin.")
    with st.form("register"):
        c1, c2 = st.columns(2)
        name = c1.text_input("Full name")
        email = c2.text_input("Work email")
        org = c1.text_input("Organization name")
        industry = c2.text_input("Industry (optional)")
        password = st.text_input("Password", type="password",
                                 help="At least 10 characters with upper-case, lower-case and a digit.")
        confirm = st.text_input("Confirm password", type="password")
        if st.form_submit_button("Create organization", type="primary", width="stretch"):
            if password != confirm:
                st.error("Passwords do not match.")
                return
            data = call(api.post, "/auth/register", auth=False, json={
                "full_name": name, "email": email.strip(), "password": password,
                "organization_name": org, "industry": industry or None})
            if data:
                api.store_session(data)
                st.rerun()


def _invite_tab() -> None:
    st.caption("Paste the invitation code your administrator shared with you.")
    token = st.text_input("Invitation code", key="invite_token")
    if token:
        preview = call(api.get, "/invitations/preview", params={"token": token.strip()}, auth=False)
        if preview:
            st.info(f"Join **{preview['organization_name']}** as **{preview['role'].replace('_', ' ').title()}** "
                    f"({preview['email']}).")
            with st.form("accept"):
                name = st.text_input("Full name")
                password = st.text_input("Choose a password (or your existing password)", type="password")
                if st.form_submit_button("Accept invitation", type="primary", width="stretch"):
                    data = call(api.post, "/invitations/accept", auth=False,
                                json={"token": token.strip(), "full_name": name, "password": password})
                    if data:
                        api.store_session(data)
                        st.rerun()


def _reset_tab() -> None:
    with st.form("reset_request"):
        email = st.text_input("Account email")
        if st.form_submit_button("Send reset code", width="stretch"):
            data = call(api.post, "/auth/password-reset/request", auth=False, json={"email": email.strip()})
            if data:
                st.success(data["message"])
                if data.get("dev_token"):
                    st.info("Development mode (no email server): your reset code is shown below.")
                    st.code(data["dev_token"])
    with st.form("reset_confirm"):
        token = st.text_input("Reset code")
        new = st.text_input("New password", type="password")
        if st.form_submit_button("Set new password", width="stretch"):
            data = call(api.post, "/auth/password-reset/confirm", auth=False,
                        json={"token": token.strip(), "new_password": new})
            if data:
                st.success(data["message"])


def render_auth() -> None:
    _, mid, _ = st.columns([1, 1.6, 1])
    with mid:
        _hero()
        if not st.session_state.get("_backend_awake"):
            health = api.backend_health()
            if health is None:
                with st.spinner("Waking up the server… free hosting sleeps when idle, "
                                "so the first visit can take up to a minute."):
                    health = api.wait_for_backend(90)
            if health is None:
                st.error(f"The KnowSphere API is not reachable at {api.API_URL}. "
                         "Please refresh in a minute.", icon="🔌")
            else:
                st.session_state["_backend_awake"] = True
        cfg = api.public_config()
        if cfg.get("public_demo_notice"):
            st.info(cfg["public_demo_notice"], icon=":material/waving_hand:")
        sections = [("Sign in", _sign_in_tab)]
        if cfg.get("allow_public_registration", True):
            sections.append(("Create organization", _register_tab))
        sections += [("Accept invitation", _invite_tab), ("Forgot password", _reset_tab)]
        for tab, (_, render) in zip(st.tabs([name for name, _ in sections]), sections):
            with tab:
                render()
