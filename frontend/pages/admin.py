from __future__ import annotations

import json

import pandas as pd
import streamlit as st

from components.ui import call, empty_state, metric_row, page_header
from services import api_client as api
from utils.format import compact_number, relative_time, short_dt

page_header("Platform Administration",
            "Manage organizations and accounts. Tenant documents and conversations are not accessible here.",
            "Super Admin")

stats = call(api.get, "/admin/stats")
if stats is None:
    st.stop()
metric_row([
    ("Organizations", stats["organizations"], f"{stats['active_organizations']} active", "🏢"),
    ("Users", compact_number(stats["users"]), "platform-wide", "👥"),
    ("Documents", compact_number(stats["documents"]), f"{compact_number(stats['chunks'])} chunks", "📄"),
    ("Questions", compact_number(stats["questions"]), f"{compact_number(stats['tokens'])} tokens", "❓"),
])
st.write("")

t_orgs, t_users, t_activity = st.tabs(["Organizations", "Users", "Platform activity"])

with t_orgs:
    with st.expander("Create organization", icon=":material/add_business:"):
        with st.form("new_org", clear_on_submit=True):
            c1, c2 = st.columns(2)
            name = c1.text_input("Organization name")
            industry = c2.text_input("Industry")
            admin_email = st.text_input("First Company Admin's email")
            if st.form_submit_button("Create", type="primary"):
                res = call(api.post, "/admin/organizations",
                           json={"name": name, "industry": industry or None, "admin_email": admin_email})
                if res:
                    st.session_state["new_org_token"] = res
    if st.session_state.get("new_org_token"):
        res = st.session_state["new_org_token"]
        st.success(f"Organization created (ID `{res['slug']}`). Share this one-time invitation code with the admin:")
        st.code(res["admin_invitation_token"])
    orgs = call(api.get, "/admin/organizations") or []
    if not orgs:
        empty_state("No organizations yet", icon="🏢")
    for o in orgs:
        with st.container(border=True):
            c1, c2, c3, c4 = st.columns([3, 1, 1, 1])
            c1.markdown(f"**{o['name']}** · `{o['slug']}`  \n<span style='opacity:.65;font-size:.85rem'>"
                        f"{o['industry'] or '—'} · created {relative_time(o['created_at'])}</span>",
                        unsafe_allow_html=True)
            c2.metric("Members", o["members"])
            c3.metric("Documents", o["documents"])
            label = "Deactivate" if o["is_active"] else "Activate"
            if c4.button(label, key=f"org-{o['id']}", width="stretch"):
                call(api.patch, f"/admin/organizations/{o['id']}", json={"is_active": not o["is_active"]})
                st.rerun()

with t_users:
    q = st.text_input("Search users", placeholder="Name or email")
    users = call(api.get, "/admin/users", params={"q": q or None, "limit": 200})
    if users:
        df = pd.DataFrame([{
            "Name": u["full_name"], "Email": u["email"], "Active": u["is_active"], "Super Admin": u["is_super_admin"],
            "Organizations": ", ".join(f"{m['organization']} ({m['role']})" for m in u["memberships"]) or "—",
            "Last login": relative_time(u["last_login_at"]),
        } for u in users["items"]])
        ev = st.dataframe(df, hide_index=True, width="stretch", on_select="rerun", selection_mode="single-row")
        if ev and ev.selection.rows:
            u = users["items"][ev.selection.rows[0]]
            c1, c2 = st.columns(2)
            if c1.button("Deactivate account" if u["is_active"] else "Activate account", width="stretch"):
                call(api.patch, f"/admin/users/{u['id']}", json={"is_active": not u["is_active"]})
                st.rerun()
            if c2.button("Revoke Super Admin" if u["is_super_admin"] else "Make Super Admin", width="stretch"):
                call(api.patch, f"/admin/users/{u['id']}", json={"is_super_admin": not u["is_super_admin"]})
                st.rerun()

with t_activity:
    logs = call(api.get, "/admin/activity", params={"limit": 200})
    if logs and logs["items"]:
        st.dataframe(pd.DataFrame([{
            "Time": short_dt(l["created_at"]), "Event": l["action"], "User": l["user_email"] or "—",
            "Details": json.dumps(l["details"]) if l["details"] else "",
        } for l in logs["items"]]), hide_index=True, width="stretch", height=520)
    else:
        empty_state("No activity yet", icon="🗒️")
