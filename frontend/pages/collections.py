from __future__ import annotations

import streamlit as st

from components.ui import call, empty_state, esc, page_header
from services import api_client as api
from utils import state

can_manage = state.can("collections.manage")
page_header("Collections", "Group related documents to browse and search them together.", "Knowledge")

cols = call(api.get, "/collections")
if cols is None:
    st.stop()
docs = (call(api.get, "/documents", params={"limit": 500}, quiet=True) or {"items": []})["items"]
doc_by_id = {d["id"]: d for d in docs}

if can_manage:
    with st.expander("New collection", icon=":material/create_new_folder:"):
        with st.form("new_collection", clear_on_submit=True):
            c1, c2 = st.columns([3, 1])
            name = c1.text_input("Name")
            color = c2.color_picker("Color", "#6a4ce2")
            desc = st.text_area("Description", height=70)
            if st.form_submit_button("Create", type="primary"):
                if call(api.post, "/collections", json={"name": name, "description": desc or None, "color": color}):
                    state.flash(f"Collection '{name}' created.")
                    st.rerun()

if not cols:
    empty_state("No collections yet",
                "Create a collection to group policies, guides or team documents." if can_manage
                else "Your administrators haven't created any collections yet.", "🗂️")
    st.stop()

grid = st.columns(3)
for i, col in enumerate(cols):
    with grid[i % 3]:
        with st.container(border=True):
            st.markdown(
                f"""<div style="display:flex;align-items:center;gap:.55rem">
                      <span style="width:12px;height:12px;border-radius:4px;background:{esc(col['color'] or '#6a4ce2')}"></span>
                      <b>{esc(col['name'])}</b></div>
                    <div style="font-size:.85rem;opacity:.7;margin:.3rem 0 .4rem 0">{esc(col['description'] or '')}</div>""",
                unsafe_allow_html=True)
            st.caption(f"{col['document_count']} document(s)")
            for doc_id in col["documents"][:6]:
                d = doc_by_id.get(doc_id)
                if d:
                    st.markdown(f"- {esc(d['title'])}")
            if st.button("Open", key=f"open-{col['id']}", width="stretch"):
                st.session_state["open_collection"] = col["id"]

open_id = st.session_state.get("open_collection")
col = next((c for c in cols if c["id"] == open_id), None)
if col:
    st.divider()
    st.markdown(f"### {esc(col['name'])}")
    in_col = [doc_by_id[d] for d in col["documents"] if d in doc_by_id]
    if in_col:
        for d in in_col:
            c1, c2 = st.columns([5, 1])
            c1.markdown(f"📄 **{esc(d['title'])}** · {esc(d['category'] or 'Uncategorized')}")
            if can_manage and c2.button("Remove", key=f"rm-{col['id']}-{d['id']}"):
                call(api.delete, f"/collections/{col['id']}/documents/{d['id']}")
                st.rerun()
    else:
        st.caption("This collection has no documents yet.")
    if can_manage:
        available = [d for d in docs if d["id"] not in col["documents"]]
        add = st.multiselect("Add documents", [d["id"] for d in available],
                             format_func=lambda i: doc_by_id[i]["title"], key=f"add-{col['id']}")
        b1, b2, _ = st.columns([1, 1, 3])
        if b1.button("Add selected", type="primary", disabled=not add, width="stretch"):
            call(api.post, f"/collections/{col['id']}/documents", json={"document_ids": add})
            st.rerun()
        with b2.popover("Delete collection", width="stretch"):
            st.write("Documents are kept; only the grouping is removed.")
            if st.button("Delete", type="primary", key=f"del-{col['id']}"):
                call(api.delete, f"/collections/{col['id']}")
                st.session_state.pop("open_collection", None)
                st.rerun()
    if st.button("Search this collection", icon=":material/manage_search:"):
        st.session_state["search_collection"] = col["id"]
        st.switch_page("pages/search.py")
