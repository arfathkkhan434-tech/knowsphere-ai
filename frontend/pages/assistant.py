from __future__ import annotations

import streamlit as st

from components.ui import call, empty_state, page_header, source_card
from services import api_client as api
from utils.format import relative_time

SUGGESTIONS = [
    "What is the company's annual leave policy?",
    "How much is the home office stipend?",
    "What should I do if I lose my laptop?",
    "How long must my password be?",
]

page_header("AI Knowledge Assistant",
            "Answers are generated only from documents you're authorized to access, with citations.",
            "Assistant")

convs = call(api.get, "/chat/conversations", params={"limit": 50}) or {"items": []}
items = convs["items"]
active = st.session_state.get("active_conversation")
if active and active not in {c["id"] for c in items}:
    active = st.session_state["active_conversation"] = None

side, main = st.columns([1, 3], gap="large")

with side:
    if st.button("New conversation", icon=":material/add:", type="primary", width="stretch"):
        st.session_state["active_conversation"] = None
        st.rerun()
    st.caption("HISTORY")
    if not items:
        st.caption("No conversations yet.")
    for c in items:
        is_active = c["id"] == active
        if st.button(c["title"][:40] + ("…" if len(c["title"]) > 40 else ""), key=f"c-{c['id']}",
                     width="stretch", type="secondary" if not is_active else "primary",
                     help=f"{c['message_count']} messages · {relative_time(c['updated_at'])}"):
            st.session_state["active_conversation"] = c["id"]
            st.rerun()
    if active:
        with st.popover("Conversation options", width="stretch"):
            new_title = st.text_input("Rename", value=next((c["title"] for c in items if c["id"] == active), ""))
            if st.button("Save title", width="stretch"):
                call(api.patch, f"/chat/conversations/{active}", json={"title": new_title})
                st.rerun()
            if st.button("Delete conversation", icon=":material/delete:", width="stretch"):
                call(api.delete, f"/chat/conversations/{active}")
                st.session_state["active_conversation"] = None
                st.rerun()


def render_citations(msg: dict) -> None:
    cites = msg.get("citations") or []
    if not cites:
        return
    with st.expander(f"Sources ({len(cites)})", icon=":material/menu_book:"):
        for c in cites:
            source_card(c["document_title"], c["snippet"], page=c["page_number"], score=c["score"], rank=c["rank"])


def render_feedback(msg: dict) -> None:
    if msg["role"] != "assistant":
        return
    current = {1: 1, -1: 0}.get(msg.get("feedback"))
    key = f"fb-{msg['id']}"
    if key not in st.session_state and current is not None:
        st.session_state[key] = current
    choice = st.feedback("thumbs", key=key)
    if choice is not None and choice != current:
        call(api.post, f"/chat/messages/{msg['id']}/feedback", json={"value": 1 if choice == 1 else -1}, quiet=True)
        st.toast("Thanks for the feedback!")


def render_message(msg: dict) -> None:
    avatar = ":material/person:" if msg["role"] == "user" else ":material/auto_awesome:"
    with st.chat_message(msg["role"], avatar=avatar):
        st.markdown(msg["content"])
        if msg["role"] == "assistant":
            render_citations(msg)
            meta = []
            if msg.get("model"):
                meta.append(msg["model"])
            if msg.get("latency_ms"):
                meta.append(f"{msg['latency_ms'] / 1000:.1f}s")
            if msg.get("grounded") is False:
                meta.append("no supporting documents found")
            c1, c2 = st.columns([1, 5])
            with c1:
                render_feedback(msg)
            if meta:
                c2.caption(" · ".join(meta))


def ask(question: str) -> None:
    conv_id = st.session_state.get("active_conversation")
    if not conv_id:
        conv = call(api.post, "/chat/conversations", json={})
        if not conv:
            return
        conv_id = st.session_state["active_conversation"] = conv["id"]
    with st.chat_message("user", avatar=":material/person:"):
        st.markdown(question)
    with st.chat_message("assistant", avatar=":material/auto_awesome:"):
        status = st.status("Searching your organization's documents…", expanded=False)
        placeholder = st.empty()
        text, final = "", None
        try:
            for event in api.stream_answer(conv_id, question):
                kind = event["type"]
                if kind == "status":
                    status.update(label=f"Found {event['retrieved']} relevant passage(s). Writing answer…")
                elif kind == "reset":
                    text = ""
                elif kind == "delta":
                    text += event["text"]
                    placeholder.markdown(text + " ▌")
                elif kind == "done":
                    final = event["message"]
                elif kind == "error":
                    st.error(event["message"])
        except api.ApiError as exc:
            status.update(label="Failed", state="error")
            st.error(exc.message)
            return
        status.update(label="Done", state="complete")
        placeholder.markdown(final["content"] if final else text)
    st.rerun()


with main:
    messages = call(api.get, f"/chat/conversations/{active}/messages") if active else []
    if not messages:
        empty_state("Ask anything about your company's knowledge",
                    "Policies, benefits, IT and security guidelines – answers come with sources and page numbers.",
                    "✨")
        st.write("")
        cols = st.columns(2)
        for i, s in enumerate(SUGGESTIONS):
            if cols[i % 2].button(s, key=f"sugg-{i}", width="stretch"):
                st.session_state["pending_question"] = s
                st.rerun()
    for m in messages or []:
        render_message(m)

    pending = st.session_state.pop("pending_question", None)
    question = st.chat_input("Ask a question about your organization's documents…") or pending
    if question and question.strip():
        ask(question.strip())
