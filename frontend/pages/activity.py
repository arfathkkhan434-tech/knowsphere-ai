from __future__ import annotations

import json

import pandas as pd
import streamlit as st

from components.ui import call, empty_state, page_header
from services import api_client as api
from utils.format import short_dt

page_header("Activity Logs", "Audit trail of security-relevant events in your organization.", "Insights")

actions = call(api.get, "/audit-logs/actions", quiet=True) or []
c1, c2, c3 = st.columns([1.5, 1, 1])
action = c1.selectbox("Event type", ["all", *actions], label_visibility="collapsed",
                      format_func=lambda a: "All events" if a == "all" else a)
limit = c2.selectbox("Rows", [50, 100, 250, 500], index=1, label_visibility="collapsed",
                     format_func=lambda n: f"Show {n}")
page_no = c3.number_input("Page", min_value=1, value=1, step=1, label_visibility="collapsed")

params = {"limit": limit, "offset": (page_no - 1) * limit}
if action != "all":
    params["action"] = action
logs = call(api.get, "/audit-logs", params=params)
if logs is None:
    st.stop()
if not logs["items"]:
    empty_state("No events found", icon="🗒️")
    st.stop()

st.caption(f"{logs['total']} event(s) · page {page_no} of {max(1, -(-logs['total'] // limit))}")
df = pd.DataFrame([{
    "Time": short_dt(l["created_at"]),
    "Event": l["action"],
    "User": l["user_name"] or l["user_email"] or "—",
    "Resource": f"{l['resource_type']}:{(l['resource_id'] or '')[:8]}" if l["resource_type"] else "—",
    "Details": json.dumps(l["details"], ensure_ascii=False) if l["details"] else "",
    "IP": l["ip_address"] or "—",
} for l in logs["items"]])
st.dataframe(df, hide_index=True, width="stretch", height=560)
st.download_button("Export page as CSV", df.to_csv(index=False).encode(), "audit_logs.csv", "text/csv",
                   icon=":material/download:")
