from __future__ import annotations

import streamlit as st

from components.ui import call, esc
from services import api_client as api
from utils import state


def render_user_panel() -> None:
    s = state.session()
    org = s.get("organization")
    with st.sidebar:
        st.markdown(
            f"""<div class="ks-user-card">
                  <div class="ks-user-name">{esc(s['user']['full_name'])}</div>
                  <div class="ks-user-meta">{esc(s['user']['email'])}</div>
                  <div class="ks-user-meta" style="margin-top:.3rem">
                    {esc(org['name']) if org else 'Platform administration'} · {esc(state.role_label())}
                  </div>
                </div>""",
            unsafe_allow_html=True,
        )
        memberships = s.get("memberships", [])
        if len(memberships) > 1:
            names = {m["organization"]["id"]: f"{m['organization']['name']} ({state.role_label(m['role'])})"
                     for m in memberships}
            current = org["id"] if org else None
            ids = list(names)
            choice = st.selectbox("Organization", ids, index=ids.index(current) if current in ids else 0,
                                  format_func=names.get, key="org_switcher")
            if choice != current:
                data = call(api.post, "/auth/switch-organization",
                            json={"organization_id": choice, "refresh_token": s["refresh_token"]})
                if data:
                    api.store_session(data)
                    st.rerun()
        if st.button("Sign out", icon=":material/logout:", width="stretch"):
            try:
                api.post("/auth/logout", json={"refresh_token": s["refresh_token"]}, auth=False)
            except api.ApiError:
                pass
            api.clear_session()
            st.rerun()
