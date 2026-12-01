from __future__ import annotations

import pandas as pd
import streamlit as st

from components.ui import badge, call, empty_state, esc, metric_row, page_header, status_badge
from services import api_client as api
from utils import state
from utils.format import human_bytes, relative_time, short_dt

ROLES = {"company_admin": "Company Admin", "hr_manager": "HR Manager", "employee": "Employee"}
can_manage = state.can("documents.manage")
org_settings = (call(api.get, "/organizations/current/settings", quiet=True) or {})
can_upload = state.can("documents.upload") or org_settings.get("allow_employee_uploads", False)

page_header("Documents", "Upload, organize and monitor the knowledge your assistant can use.", "Knowledge")


# ---------------- Upload ----------------
if can_upload:
    with st.expander("Upload documents", icon=":material/upload:", expanded=False):
        sys_limits = (call(api.get, "/system/status", quiet=True) or {}).get("limits", {})
        with st.form("upload", clear_on_submit=True):
            files = st.file_uploader(
                f"PDF, DOCX, TXT, Markdown or CSV · max {sys_limits.get('max_upload_mb', 25)} MB each",
                type=["pdf", "docx", "txt", "md", "markdown", "csv"], accept_multiple_files=True)
            c1, c2 = st.columns(2)
            category = c1.text_input("Category", placeholder="e.g. HR, IT, Security")
            tags = c2.text_input("Tags", placeholder="comma separated, e.g. leave, benefits")
            description = st.text_area("Description", height=70)
            visibility = st.multiselect(
                "Restrict to roles (leave empty for everyone in the organization)",
                list(ROLES), format_func=ROLES.get,
                help="Company Admins can always see every document.")
            submitted = st.form_submit_button("Upload & index", type="primary", icon=":material/cloud_upload:")
        if submitted:
            if not files:
                st.warning("Choose at least one file.")
            for f in files or []:
                data = call(api.post, "/documents", error_prefix=f"{f.name}: ",
                            files={"file": (f.name, f.getvalue(), f.type or "application/octet-stream")},
                            data={"category": category, "tags": tags, "description": description,
                                  "allowed_roles": ",".join(visibility)})
                if data:
                    state.flash(f"Uploaded {f.name} – indexing started.")
            if files:
                st.rerun()


# ---------------- Filters + list ----------------
cats = call(api.get, "/documents/categories", quiet=True) or []
f1, f2, f3, f4 = st.columns([2, 1, 1, 0.6])
q = f1.text_input("Search by title", placeholder="Search documents…", label_visibility="collapsed")
status = f2.selectbox("Status", ["All", "indexed", "processing", "uploaded", "failed"], label_visibility="collapsed",
                      format_func=lambda s: "All statuses" if s == "All" else s.title())
category = f3.selectbox("Category", ["All", *cats], label_visibility="collapsed",
                        format_func=lambda s: "All categories" if s == "All" else s)
if f4.button("Refresh", icon=":material/refresh:", width="stretch"):
    st.rerun()

params = {"limit": 500}
if q:
    params["q"] = q
if status != "All":
    params["status"] = status
if category != "All":
    params["category"] = category
result = call(api.get, "/documents", params=params)
if result is None:
    st.stop()
docs = result["items"]


@st.fragment(run_every=4)
def processing_watcher(ids: list[str]) -> None:
    """Poll documents that are still processing and rerun the page when they finish."""
    pending = []
    for doc_id in ids:
        d = call(api.get, f"/documents/{doc_id}", quiet=True)
        if d and d["status"] in ("uploaded", "processing"):
            pending.append(d["title"])
    if pending:
        st.info(f"Indexing {len(pending)} document(s): {', '.join(pending[:4])}…", icon="⏳")
    else:
        st.rerun()


in_flight = [d["id"] for d in docs if d["status"] in ("uploaded", "processing")]
if in_flight:
    processing_watcher(in_flight)

if not docs:
    if q or status != "All" or category != "All":
        empty_state("No documents match your filters", "Try a different search or clear the filters.", "🔍")
    else:
        empty_state("No documents yet",
                    "Upload your first policy or handbook above." if can_upload
                    else "No documents have been shared with you yet.", "📄")
    st.stop()

by_status = pd.Series([d["status"] for d in docs]).value_counts()
metric_row([
    ("Documents", len(docs), "matching filters", "📄"),
    ("Indexed", int(by_status.get("indexed", 0)), "ready for AI", "✅"),
    ("Chunks", sum(d["chunk_count"] for d in docs), "searchable passages", "🧩"),
    ("Failed", int(by_status.get("failed", 0)), "need attention", "⚠️"),
])
st.write("")

table = pd.DataFrame([{
    "Title": d["title"],
    "Status": d["status"].title(),
    "Type": d["file_extension"].lstrip(".").upper(),
    "Category": d["category"] or "—",
    "Tags": ", ".join(d["tags"]),
    "Visibility": "Everyone" if not d["allowed_roles"] else ", ".join(ROLES.get(r, r) for r in d["allowed_roles"]),
    "Chunks": d["chunk_count"],
    "Size": human_bytes(d["size_bytes"]),
    "Uploaded": relative_time(d["created_at"]),
} for d in docs])
event = st.dataframe(table, hide_index=True, width="stretch", on_select="rerun", selection_mode="single-row",
                     key="doc_table", column_config={"Chunks": st.column_config.NumberColumn(format="%d")})
st.caption("Select a row to view details" + (", edit metadata, re-index or delete." if can_manage else "."))

selected_rows = event.selection.rows if event and event.selection else []
focus_id = st.session_state.pop("focus_document", None)
doc = docs[selected_rows[0]] if selected_rows else next((d for d in docs if d["id"] == focus_id), None)

# ---------------- Detail panel ----------------
if doc:
    st.divider()
    head_l, head_r = st.columns([3, 1])
    head_l.markdown(f"### {esc(doc['title'])} &nbsp; {status_badge(doc['status'])}", unsafe_allow_html=True)
    raw = call(api.get, f"/documents/{doc['id']}/download", quiet=True)
    if raw:
        head_r.download_button("Download original", raw, file_name=doc["original_filename"],
                               icon=":material/download:", width="stretch")
    if doc["status"] == "failed":
        st.error(f"Processing failed: {doc['error_message']}", icon="⚠️")

    info, chunks_col = st.columns([1, 1.4], gap="large")
    with info:
        rows = [
            ("File", doc["original_filename"]), ("Type", doc["file_extension"].upper()),
            ("Size", human_bytes(doc["size_bytes"])), ("Pages", doc["page_count"] or "—"),
            ("Chunks", doc["chunk_count"]), ("Embedding model", doc["embedding_model"] or "—"),
            ("Uploaded", short_dt(doc["created_at"])), ("Indexed", short_dt(doc["indexed_at"])),
            ("SHA-256", doc["sha256"][:16] + "…"),
        ]
        st.markdown('<div class="ks-card">' + "".join(
            f'<div class="ks-status-row"><span>{k}</span><span>{esc(v)}</span></div>' for k, v in rows) + "</div>",
            unsafe_allow_html=True)
        if doc["description"]:
            st.caption(doc["description"])
        if doc["tags"]:
            st.markdown(" ".join(badge(t) for t in doc["tags"]), unsafe_allow_html=True)

    with chunks_col:
        st.markdown("**Indexed passages**")
        chunks = call(api.get, f"/documents/{doc['id']}/chunks", params={"limit": 50}, quiet=True)
        if chunks and chunks["items"]:
            for c in chunks["items"][:8]:
                label = f"Chunk {c['chunk_index'] + 1}" + (f" · page {c['page_number']}" if c["page_number"] else "")
                with st.expander(label):
                    st.write(c["content"])
            if chunks["total"] > 8:
                st.caption(f"Showing 8 of {chunks['total']} passages.")
        else:
            st.caption("No passages indexed yet.")

    if can_manage:
        st.markdown("#### Manage")
        with st.form(f"edit-{doc['id']}"):
            c1, c2 = st.columns(2)
            title = c1.text_input("Title", doc["title"])
            category_in = c2.text_input("Category", doc["category"] or "")
            tags_in = st.text_input("Tags (comma separated)", ", ".join(doc["tags"]))
            desc_in = st.text_area("Description", doc["description"] or "", height=70)
            roles_in = st.multiselect("Restrict to roles (empty = everyone)", list(ROLES), doc["allowed_roles"],
                                      format_func=ROLES.get)
            if st.form_submit_button("Save changes", type="primary"):
                ok = call(api.patch, f"/documents/{doc['id']}", json={
                    "title": title, "category": category_in or None, "description": desc_in or None,
                    "tags": [t.strip() for t in tags_in.split(",") if t.strip()], "allowed_roles": roles_in})
                if ok:
                    state.flash("Document updated.")
                    st.rerun()
        a1, a2, _ = st.columns([1, 1, 3])
        if a1.button("Re-index", icon=":material/sync:", width="stretch",
                     disabled=doc["status"] == "processing"):
            if call(api.post, f"/documents/{doc['id']}/reindex"):
                state.flash("Re-indexing started.")
                st.rerun()
        with a2.popover("Delete", icon=":material/delete:", width="stretch"):
            st.write(f"Delete **{doc['title']}** and all its indexed passages? This cannot be undone.")
            if st.button("Yes, delete permanently", type="primary"):
                call(api.delete, f"/documents/{doc['id']}")
                state.flash("Document deleted.")
                st.rerun()
