from __future__ import annotations

import pandas as pd
import streamlit as st

from components.ui import call, empty_state, esc, metric_row, page_header
from services import api_client as api
from utils import state
from utils.format import relative_time, short_dt

ROLES = {"company_admin": "Company Admin", "hr_manager": "HR Manager", "employee": "Employee"}
can_manage = state.can("members.manage")

page_header("Employees", "Directory of everyone in your organization.", "People")

if can_manage:
    tab_dir, tab_inv = st.tabs(["Directory", "Invitations"])
else:
    tab_dir, tab_inv = st.container(), None

with tab_dir:
    f1, f2, f3 = st.columns([2, 1, 1])
    q = f1.text_input("Search", placeholder="Name or email", label_visibility="collapsed")
    role = f2.selectbox("Role", ["all", *ROLES], format_func=lambda r: "All roles" if r == "all" else ROLES[r],
                        label_visibility="collapsed")
    active = f3.selectbox("Status", ["all", "active", "inactive"], label_visibility="collapsed",
                          format_func=lambda s: {"all": "All statuses"}.get(s, s.title()))
    params = {"limit": 500}
    if q:
        params["q"] = q
    if role != "all":
        params["role"] = role
    if active != "all":
        params["active"] = active == "active"
    data = call(api.get, "/users", params=params)
    if data is None:
        st.stop()
    members = data["items"]
    metric_row([
        ("Members", data["total"], "matching filters", "👥"),
        ("Active", sum(m["is_active"] for m in members), "can sign in", "✅"),
        ("Admins", sum(m["role"] == "company_admin" for m in members), "company admins", "🛡️"),
        ("HR managers", sum(m["role"] == "hr_manager" for m in members), "manage HR content", "🗂️"),
    ])
    st.write("")
    if not members:
        empty_state("No members match your filters", icon="🔍")
    else:
        df = pd.DataFrame([{
            "Name": m["full_name"], "Email": m["email"], "Role": ROLES.get(m["role"], m["role"]),
            "Department": m["department"] or "—", "Title": m["job_title"] or "—",
            "Status": "Active" if m["is_active"] else "Inactive",
            "Last login": relative_time(m["last_login_at"]), "Joined": short_dt(m["joined_at"]),
        } for m in members])
        ev = st.dataframe(df, hide_index=True, width="stretch", on_select="rerun" if can_manage else "ignore",
                          selection_mode="single-row", key="members_table")
        if can_manage and ev and ev.selection.rows:
            m = members[ev.selection.rows[0]]
            st.markdown(f"#### Edit {esc(m['full_name'])}")
            with st.form(f"member-{m['user_id']}"):
                c1, c2 = st.columns(2)
                new_role = c1.selectbox("Role", list(ROLES), index=list(ROLES).index(m["role"]), format_func=ROLES.get)
                dept = c2.text_input("Department", m["department"] or "")
                title = c1.text_input("Job title", m["job_title"] or "")
                is_active = c2.toggle("Active", m["is_active"],
                                      help="Deactivated members are signed out and cannot access the organization.")
                if st.form_submit_button("Save", type="primary"):
                    if call(api.patch, f"/users/{m['user_id']}", json={
                            "role": new_role, "department": dept or None, "job_title": title or None,
                            "is_active": is_active}):
                        state.flash("Member updated.")
                        st.rerun()

if tab_inv is not None:
    with tab_inv:
        with st.form("invite", clear_on_submit=True):
            st.markdown("**Invite a new member**")
            c1, c2, c3 = st.columns([2, 1, 1])
            email = c1.text_input("Email")
            inv_role = c2.selectbox("Role", list(ROLES), index=2, format_func=ROLES.get)
            dept = c3.text_input("Department")
            if st.form_submit_button("Send invitation", type="primary", icon=":material/person_add:"):
                inv = call(api.post, "/invitations", json={"email": email, "role": inv_role,
                                                           "department": dept or None})
                if inv:
                    st.session_state["last_invite"] = inv
        inv = st.session_state.get("last_invite")
        if inv:
            st.success(f"Invitation created for {inv['email']}. No email server is configured in development, "
                       "so share this one-time code with them (they paste it under “Accept invitation”):")
            st.code(inv["token"])
            st.caption("The code is shown only once and expires " + short_dt(inv["expires_at"]) + ".")
        st.markdown("**Invitations**")
        invs = call(api.get, "/invitations") or []
        if not invs:
            empty_state("No invitations yet", icon="✉️")
        for i in invs:
            c1, c2, c3, c4 = st.columns([2.5, 1.2, 1.2, 1])
            c1.write(i["email"])
            c2.write(ROLES.get(i["role"], i["role"]))
            c3.write(i["status"].title())
            if i["status"] == "pending" and c4.button("Revoke", key=f"rev-{i['id']}"):
                call(api.delete, f"/invitations/{i['id']}")
                st.rerun()
