from __future__ import annotations

import pandas as pd
import streamlit as st

from components import charts
from components.ui import call, empty_state, metric_row, page_header
from services import api_client as api
from utils.format import compact_number

page_header("AI Usage", "Token consumption and request volume for chat, search and indexing.", "Insights")

days = st.segmented_control("Period", [7, 30, 90], default=30, format_func=lambda d: f"Last {d} days",
                            label_visibility="collapsed") or 30
usage = call(api.get, "/analytics/usage", params={"days": days})
act = call(api.get, "/analytics/activity", params={"days": days}, quiet=True)
if usage is None:
    st.stop()

kinds = {k["kind"]: k for k in usage["by_kind"]}


def tokens(kind: str) -> int:
    k = kinds.get(kind)
    return (k["prompt_tokens"] + k["completion_tokens"]) if k else 0


total = sum(tokens(k) for k in kinds)
metric_row([
    ("Total tokens", compact_number(total), f"last {days} days", "⚡"),
    ("Chat requests", compact_number(kinds.get("chat", {}).get("requests", 0)),
     f"{compact_number(tokens('chat'))} tokens", "💬"),
    ("Searches", compact_number(kinds.get("search", {}).get("requests", 0)), "embedding only", "🔎"),
    ("Indexing jobs", compact_number(kinds.get("embedding", {}).get("requests", 0)),
     f"~{compact_number(tokens('embedding'))} tokens embedded locally", "🧩"),
])
st.caption("Chat tokens are reported by the LLM provider (or estimated when unavailable). Embeddings run locally, "
           "so indexing tokens are estimates with no API cost.")

if act and sum(d["value"] for d in act["tokens"]):
    df = pd.DataFrame({"date": pd.to_datetime([d["date"] for d in act["tokens"]]),
                       "tokens": [d["value"] for d in act["tokens"]]})
    charts.time_series(df, "date", {"tokens": "Tokens"}, title="Daily token consumption", key="usage-ts", area=True)

c1, c2 = st.columns(2, gap="large")
with c1:
    st.markdown("**By provider and model**")
    if usage["by_model"]:
        st.dataframe(pd.DataFrame(usage["by_model"]).rename(columns=str.title), hide_index=True, width="stretch")
    else:
        empty_state("No usage yet", icon="⚡")
with c2:
    if usage["top_users"]:
        df = pd.DataFrame(usage["top_users"]).rename(columns={"name": "Employee", "questions": "Questions"})
        charts.bar(df, "Employee", "Questions", title="Most active employees", key="usage-users",
                   height=max(220, 44 * len(df) + 60), value_name="Questions")
    else:
        st.markdown("**Most active employees**")
        empty_state("No questions yet", icon="👥")
