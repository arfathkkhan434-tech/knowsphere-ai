from __future__ import annotations

from collections import defaultdict

import pandas as pd
import streamlit as st

from components import charts
from components.ui import call, empty_state, esc, page_header
from services import api_client as api

ROLES = {"company_admin": "Company Admin", "hr_manager": "HR Manager", "employee": "Employee"}
page_header("Teams", "Members grouped by department.", "People")

data = call(api.get, "/users", params={"limit": 500})
if data is None:
    st.stop()
members = data["items"]
if not members:
    empty_state("No members yet", icon="👥")
    st.stop()

teams: dict[str, list[dict]] = defaultdict(list)
for m in members:
    teams[m["department"] or "Unassigned"].append(m)

df = pd.DataFrame([{"Department": k, "Members": len(v)} for k, v in teams.items()])
charts.bar(df, "Department", "Members", title="Members per department", key="teams-size",
           height=max(200, 48 * len(df) + 60), value_name="Members")

grid = st.columns(3)
for i, (dept, people) in enumerate(sorted(teams.items(), key=lambda kv: (-len(kv[1]), kv[0]))):
    with grid[i % 3]:
        with st.container(border=True):
            st.markdown(f"**{esc(dept)}** · {len(people)} member(s)")
            for p in sorted(people, key=lambda p: p["full_name"]):
                status = "" if p["is_active"] else " · inactive"
                st.markdown(f"<div style='font-size:.88rem'>{esc(p['full_name'])} "
                            f"<span style='opacity:.6'>— {esc(p['job_title'] or ROLES.get(p['role']))}{status}</span></div>",
                            unsafe_allow_html=True)
