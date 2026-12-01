from __future__ import annotations

import pandas as pd
import streamlit as st

from components import charts
from components.ui import call, empty_state, metric_row, page_header
from services import api_client as api
from utils.format import compact_number, relative_time

page_header("Analytics", "How your organization uses its knowledge base. All figures come from live data.",
            "Insights")

days = st.segmented_control("Period", [7, 30, 90], default=30, format_func=lambda d: f"Last {d} days",
                            label_visibility="collapsed") or 30

act = call(api.get, "/analytics/activity", params={"days": days})
ret = call(api.get, "/analytics/retrieval", params={"days": days})
docs = call(api.get, "/analytics/documents")
logins = call(api.get, "/analytics/login-activity", params={"days": days}, quiet=True)
if not (act and ret and docs):
    st.stop()


def series(key: str, source: dict = act) -> list[int]:
    return [d["value"] for d in source[key]]


dates = pd.to_datetime([d["date"] for d in act["questions"]])
total_q = sum(series("questions"))
grounded = ret["grounded_rate"]
metric_row([
    ("Questions", compact_number(total_q), f"last {days} days", "❓"),
    ("Answered from documents", f"{grounded * 100:.0f}%" if grounded is not None else "—",
     f"{ret['unanswered']} without sufficient evidence", "🎯"),
    ("Avg. top relevance", f"{ret['avg_top_score']:.2f}" if ret["avg_top_score"] is not None else "—",
     "cosine similarity of best passage", "📐"),
    ("Avg. response time", f"{ret['avg_latency_ms'] / 1000:.1f}s" if ret["avg_latency_ms"] else "—",
     f"👍 {ret['feedback_positive']} · 👎 {ret['feedback_negative']}", "⏱️"),
])
st.write("")

c1, c2 = st.columns(2, gap="large")
with c1:
    if total_q:
        charts.time_series(pd.DataFrame({"date": dates, "questions": series("questions")}), "date",
                           {"questions": "Questions"}, title="Questions asked", key="an-q", area=True)
    else:
        st.markdown("**Questions asked**")
        empty_state("No questions in this period", icon="💬")
with c2:
    active_df = pd.DataFrame({"date": dates, "active": series("active_users")})
    if logins:
        active_df["logins"] = [d["value"] for d in logins["logins"]]
    if active_df.drop(columns="date").to_numpy().sum():
        cols = {"active": "Users asking questions"}
        if "logins" in active_df:
            cols["logins"] = "Users signing in"
        charts.time_series(active_df, "date", cols, title="Active employees", key="an-active")
    else:
        st.markdown("**Active employees**")
        empty_state("No activity in this period", icon="👥")

c3, c4 = st.columns(2, gap="large")
with c3:
    uploads = series("uploads")
    if sum(uploads):
        charts.time_series(pd.DataFrame({"date": dates, "uploads": uploads}), "date", {"uploads": "Uploads"},
                           title="Document uploads", key="an-up", area=True)
    else:
        st.markdown("**Document uploads**")
        empty_state("No uploads in this period", icon="📄")
with c4:
    if docs["most_cited"]:
        df = pd.DataFrame(docs["most_cited"]).rename(columns={"title": "Document", "citations": "Citations"})
        charts.bar(df, "Document", "Citations", title="Most-used documents (citations)", key="an-top",
                   height=max(220, 44 * len(df) + 60), value_name="Citations")
    else:
        st.markdown("**Most-used documents**")
        empty_state("No citations yet", "Documents appear here once the assistant cites them.", "📚")

c5, c6 = st.columns(2, gap="large")
with c5:
    if docs["by_category"]:
        df = pd.DataFrame([{"Category": k, "Documents": v} for k, v in docs["by_category"].items()])
        charts.bar(df, "Category", "Documents", title="Documents by category", key="an-cat",
                   height=max(200, 44 * len(df) + 60), value_name="Documents")
with c6:
    st.markdown("**Retrieval statistics**")
    st.dataframe(pd.DataFrame([
        ("AI queries", ret["queries"]),
        ("Queries with no relevant passages", ret["no_result_queries"]),
        ("Avg. passages retrieved", ret["avg_chunks_retrieved"] if ret["avg_chunks_retrieved"] is not None else "—"),
        ("Grounded answers", ret["grounded_answers"]),
        ("Insufficient-evidence answers", ret["unanswered"]),
    ], columns=["Metric", "Value"]).astype(str), hide_index=True, width="stretch")

st.markdown("#### Failed document processing")
if docs["failed"]:
    st.dataframe(pd.DataFrame([{"Document": f["title"], "Error": f["error"], "When": relative_time(f["updated_at"])}
                               for f in docs["failed"]]), hide_index=True, width="stretch")
else:
    st.success("No failed processing jobs.", icon="✅")
