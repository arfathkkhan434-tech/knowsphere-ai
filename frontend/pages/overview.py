from __future__ import annotations

import pandas as pd
import streamlit as st

from components import charts
from components.ui import badge, call, empty_state, esc, metric_row, page_header, status_badge, status_rows
from services import api_client as api
from utils import state
from utils.format import compact_number, relative_time

first_name = state.user()["full_name"].split()[0]
page_header(f"Welcome back, {first_name}", f"{state.org()['name']} · knowledge workspace overview", "Overview")

ov = call(api.get, "/analytics/overview")
if ov is None:
    st.stop()

docs = ov["documents"]
org_wide = ov["scope"] == "organization"
metric_row([
    ("Documents", compact_number(docs["total"]), f"{docs['by_status']['indexed']} indexed", "📄"),
    ("Indexed chunks", compact_number(ov["chunks"]), "searchable passages", "🧩"),
    ("Employees" if org_wide else "My conversations",
     compact_number(ov["members"]) if org_wide else len(ov["recent_conversations"]),
     "active members" if org_wide else "recent", "👥" if org_wide else "💬"),
    ("Questions asked", compact_number(ov["questions"]), "organization-wide" if org_wide else "by you", "❓"),
    ("AI tokens", compact_number(ov["tokens"]),
     f"{ov['chat_requests']} chats · {ov['search_requests']} searches", "⚡"),
])
st.write("")

if docs["total"] == 0:
    empty_state(
        "Your knowledge base is empty",
        "Upload policies, handbooks and guides on the Documents page, then ask the AI Assistant about them."
        if state.can("documents.upload") else
        "Your administrators haven't shared any documents yet. Check back soon.",
        "🚀",
    )
    if state.can("documents.upload"):
        st.page_link("pages/documents.py", label="Upload your first document", icon=":material/upload:")
    st.stop()

left, right = st.columns([1.6, 1], gap="large")

with left:
    if org_wide:
        act = call(api.get, "/analytics/activity", params={"days": 30}, quiet=True)
        if act:
            df = pd.DataFrame({"date": pd.to_datetime([d["date"] for d in act["questions"]]),
                               "questions": [d["value"] for d in act["questions"]],
                               "uploads": [d["value"] for d in act["uploads"]]})
            if df[["questions", "uploads"]].to_numpy().sum() == 0:
                st.markdown("**Activity – last 30 days**")
                empty_state("No activity yet", "Questions and uploads will appear here.", "📈")
            else:
                charts.time_series(df, "date", {"questions": "Questions", "uploads": "Uploads"},
                                   title="Activity – last 30 days", key="ov-activity")

    st.markdown("#### Recent uploads")
    rows = "".join(
        f"""<div class="ks-status-row"><span>{esc(d['title'])} {badge(d['file_extension'].lstrip('.').upper())}</span>
            <span>{status_badge(d['status'])} &nbsp; <span style="opacity:.65">{relative_time(d['created_at'])}</span></span></div>"""
        for d in ov["recent_documents"]
    )
    st.markdown(f'<div class="ks-card">{rows}</div>', unsafe_allow_html=True)

with right:
    st.markdown("#### Processing status")
    status_rows([
        ("Indexed", str(docs["by_status"]["indexed"]), "ok"),
        ("Processing / queued", str(docs["by_status"]["processing"] + docs["by_status"]["uploaded"]),
         "warn" if docs["by_status"]["processing"] + docs["by_status"]["uploaded"] else ""),
        ("Failed", str(docs["by_status"]["failed"]), "bad" if docs["by_status"]["failed"] else ""),
    ])
    st.write("")
    st.markdown("#### Your recent conversations")
    if ov["recent_conversations"]:
        for c in ov["recent_conversations"]:
            if st.button(f"💬 {c['title'][:48]}", key=f"conv-{c['id']}", width="stretch",
                         help=f"Updated {relative_time(c['updated_at'])}"):
                st.session_state["active_conversation"] = c["id"]
                st.switch_page("pages/assistant.py")
    else:
        empty_state("No conversations yet", "Ask the AI Assistant your first question.", "💬")
    st.write("")
    st.markdown("#### System status")
    sysinfo = call(api.get, "/system/status", quiet=True)
    if sysinfo:
        llm = sysinfo["llm"]
        status_rows([
            ("Database + pgvector", f"OK · v{sysinfo['database']['pgvector']}" if sysinfo["database"]["ok"] else "Down",
             "ok" if sysinfo["database"]["ok"] else "bad"),
            ("Embeddings", sysinfo["embeddings"]["model"].split("/")[-1], "ok"),
            ("LLM", f"{llm['provider']} · {llm['model']}" if llm["configured"] else "Not configured (passage mode)",
             "ok" if llm["configured"] else "warn"),
            ("Processing", sysinfo["processing"]["mode"],
             "bad" if sysinfo["processing"]["redis_ok"] is False else "ok"),
        ])
