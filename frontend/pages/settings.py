from __future__ import annotations

import streamlit as st

from components.ui import call, page_header, status_rows
from services import api_client as api
from utils import state
from utils.format import short_dt

page_header("Settings", "Your profile, security and organization configuration.", "Account")

is_admin = state.can("org.manage")
tab_names = ["Profile", "Security"]
if state.org():
    tab_names += ["Organization", "AI & processing"]
tabs = dict(zip(tab_names, st.tabs(tab_names)))

me = call(api.get, "/auth/me")
if me is None:
    st.stop()
user = me["user"]

with tabs["Profile"]:
    with st.form("profile"):
        name = st.text_input("Full name", user["full_name"])
        st.text_input("Email", user["email"], disabled=True)
        if st.form_submit_button("Save profile", type="primary"):
            if call(api.patch, "/auth/me", json={"full_name": name}):
                state.session()["user"]["full_name"] = name
                state.flash("Profile updated.")
                st.rerun()
    st.caption(f"Role: {state.role_label()} · Member since {short_dt(user['created_at'])}")

with tabs["Security"]:
    if user["email_verified_at"]:
        st.success(f"Email verified on {short_dt(user['email_verified_at'])}.", icon="✅")
    else:
        st.warning("Your email address is not verified yet.", icon="✉️")
        if st.button("Send verification code"):
            r = call(api.post, "/auth/verify-email/request")
            if r and r.get("dev_token"):
                st.session_state["verify_token"] = r["dev_token"]
        if st.session_state.get("verify_token"):
            st.caption("Development mode (no email server): your verification code")
            st.code(st.session_state["verify_token"])
        with st.form("verify"):
            code = st.text_input("Verification code")
            if st.form_submit_button("Verify email") and call(api.post, "/auth/verify-email/confirm",
                                                              json={"token": code.strip()}):
                st.session_state.pop("verify_token", None)
                state.flash("Email verified.")
                st.rerun()
    st.markdown("#### Change password")
    with st.form("password", clear_on_submit=True):
        current = st.text_input("Current password", type="password")
        new = st.text_input("New password", type="password",
                            help="At least 10 characters with upper-case, lower-case and a digit.")
        confirm = st.text_input("Confirm new password", type="password")
        if st.form_submit_button("Change password", type="primary"):
            if new != confirm:
                st.error("Passwords do not match.")
            elif call(api.post, "/auth/change-password", json={"current_password": current, "new_password": new}):
                st.success("Password changed. Other sessions have been signed out.")

if "Organization" in tabs:
    with tabs["Organization"]:
        org = call(api.get, "/organizations/current")
        if org:
            with st.form("org"):
                c1, c2 = st.columns(2)
                o_name = c1.text_input("Organization name", org["name"], disabled=not is_admin)
                industry = c2.text_input("Industry", org["industry"] or "", disabled=not is_admin)
                desc = st.text_area("Description", org["description"] or "", disabled=not is_admin)
                st.caption(f"Organization ID (used at sign-in): `{org['slug']}`")
                if st.form_submit_button("Save organization", type="primary", disabled=not is_admin):
                    if call(api.patch, "/organizations/current",
                            json={"name": o_name, "industry": industry or None, "description": desc or None}):
                        state.flash("Organization updated.")
                        st.rerun()
            if not is_admin:
                st.caption("Only Company Admins can change organization settings.")

    with tabs["AI & processing"]:
        cfg = call(api.get, "/organizations/current/settings")
        sysinfo = call(api.get, "/system/status", quiet=True)
        left, right = st.columns([1.2, 1], gap="large")
        with left:
            st.markdown("#### Document processing & retrieval")
            if cfg:
                with st.form("org_settings"):
                    c1, c2 = st.columns(2)
                    size = c1.number_input("Chunk size (characters)", 200, 4000, cfg["chunk_size"], 100,
                                           disabled=not is_admin)
                    overlap = c2.number_input("Chunk overlap (characters)", 0, 1000, cfg["chunk_overlap"], 25,
                                              disabled=not is_admin)
                    top_k = c1.number_input("Passages per answer (top-k)", 1, 20, cfg["retrieval_top_k"],
                                            disabled=not is_admin)
                    min_score = c2.slider("Minimum relevance to answer", 0.0, 0.9,
                                          float(cfg["retrieval_min_score"]), 0.01, disabled=not is_admin,
                                          help="Below this similarity the assistant reports insufficient information.")
                    uploads = st.toggle("Allow employees to upload documents", cfg["allow_employee_uploads"],
                                        disabled=not is_admin)
                    if st.form_submit_button("Save settings", type="primary", disabled=not is_admin):
                        if call(api.put, "/organizations/current/settings", json={
                                "chunk_size": size, "chunk_overlap": overlap, "retrieval_top_k": top_k,
                                "retrieval_min_score": min_score, "allow_employee_uploads": uploads}):
                            state.flash("Settings saved. Re-index documents to apply new chunking settings.")
                            st.rerun()
        with right:
            st.markdown("#### AI provider")
            if sysinfo:
                llm, emb = sysinfo["llm"], sysinfo["embeddings"]
                status_rows([
                    ("LLM provider", llm["provider"], "ok" if llm["configured"] else "warn"),
                    ("LLM model", llm["model"] or "—", ""),
                    ("Status", "Configured" if llm["configured"] else "Not configured – passage mode",
                     "ok" if llm["configured"] else "warn"),
                    ("Embedding model", emb["model"], "ok"),
                    ("Vector dimension", str(emb["dimension"]), ""),
                    ("Max upload size", f"{sysinfo['limits']['max_upload_mb']} MB", ""),
                ])
            st.caption("Provider credentials are configured by your platform operator in the server's `.env` "
                       "file (LLM_PROVIDER, LLM_MODEL, LLM_API_KEY, LLM_BASE_URL). Secrets are never shown "
                       "in the browser.")
