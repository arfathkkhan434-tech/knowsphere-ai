from __future__ import annotations

import streamlit as st

from components.ui import call, empty_state, esc, page_header, plain_text, score_bar
from services import api_client as api

page_header("Semantic Search",
            "Find passages by meaning, not just keywords – across every document you can access.", "Knowledge")

collections = call(api.get, "/collections", quiet=True) or []
col_names = {c["id"]: c["name"] for c in collections}
preset = st.session_state.pop("search_collection", None)

with st.form("search"):
    query = st.text_input("What are you looking for?", placeholder="e.g. reimbursement for home internet",
                          value=st.session_state.get("last_query", ""))
    c1, c2, c3 = st.columns([1.4, 1, 1])
    options = ["all", *col_names]
    collection = c1.selectbox("Collection", options, index=options.index(preset) if preset in options else 0,
                              format_func=lambda i: "All documents" if i == "all" else col_names[i])
    top_k = c2.slider("Results", 3, 30, 10)
    min_score = c3.slider("Minimum relevance", 0.0, 0.8, 0.1, 0.05,
                          help="Cosine similarity between your query and each passage.")
    submitted = st.form_submit_button("Search", type="primary", icon=":material/search:")

if submitted and query.strip():
    st.session_state["last_query"] = query
    payload = {"query": query.strip(), "top_k": top_k, "min_score": min_score}
    if collection != "all":
        payload["collection_id"] = collection
    with st.spinner("Searching…"):
        st.session_state["search_result"] = call(api.post, "/search", json=payload)

res = st.session_state.get("search_result")
if not res:
    empty_state("Search your organization's knowledge",
                "Results show the most relevant passages with their source document, page and relevance score.", "🔎")
    st.stop()

hits = res["hits"]
st.caption(f"{len(hits)} result(s) for “{res['query']}” in {res['took_ms']} ms")
if not hits:
    empty_state("No relevant passages found", "Try rephrasing, or lower the minimum relevance.", "🤷")
    st.stop()

for i, h in enumerate(hits):
    with st.container(border=True):
        c1, c2 = st.columns([4, 1.2])
        page = f" · page {h['page_number']}" if h["page_number"] else ""
        c1.markdown(f"**{esc(h['document_title'])}**{page}")
        c2.markdown(f"<div style='text-align:right'>{score_bar(h['score'])}</div>", unsafe_allow_html=True)
        st.markdown(f"<div class='ks-source-snippet'>{esc(plain_text(h['content'])[:900])}</div>", unsafe_allow_html=True)
        if st.button("Open document", key=f"open-{i}-{h['chunk_id']}", icon=":material/open_in_new:"):
            st.session_state["focus_document"] = h["document_id"]
            st.switch_page("pages/documents.py")
