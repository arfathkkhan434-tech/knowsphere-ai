"""Multi-tenant isolation: Organization B must never see Organization A's data."""
from __future__ import annotations

import pytest

from app.rag.retrieval import retrieve
from app.security.deps import build_context
from tests.helpers import API, LEAVE_POLICY, SECURITY_POLICY, add_member, ask, auth, register_org, upload

A_SECRET = (
    "Project Nightingale roadmap. Alpha Corp will acquire a satellite startup in Q3 for 42 million "
    "dollars. Nightingale launch codes are stored in vault seven."
)


@pytest.fixture
def two_orgs(client):
    a = register_org(client, "Alpha Corp")
    b = register_org(client, "Beta Corp")
    a_doc = upload(client, a, "nightingale.txt", A_SECRET.encode(), category="Strategy")
    b_doc = upload(client, b, "leave.txt", LEAVE_POLICY.encode(), category="HR")
    assert a_doc["status"] == b_doc["status"] == "indexed"
    return a, b, a_doc, b_doc


def test_document_listing_isolated(client, two_orgs):
    a, b, a_doc, b_doc = two_orgs
    b_ids = {d["id"] for d in client.get(f"{API}/documents", headers=auth(b)).json()["items"]}
    assert b_ids == {b_doc["id"]}
    assert client.get(f"{API}/documents/categories", headers=auth(b)).json() == ["HR"]


@pytest.mark.parametrize("method,suffix", [
    ("get", ""), ("get", "/chunks"), ("get", "/download"), ("post", "/reindex"),
    ("patch", ""), ("delete", ""),
])
def test_cross_tenant_document_access_returns_404(client, two_orgs, method, suffix):
    a, b, a_doc, _ = two_orgs
    kwargs = {"json": {"title": "pwned"}} if method == "patch" else {}
    r = getattr(client, method)(f"{API}/documents/{a_doc['id']}{suffix}", headers=auth(b), **kwargs)
    assert r.status_code == 404
    # The document is untouched for its owner.
    owner_view = client.get(f"{API}/documents/{a_doc['id']}", headers=auth(a)).json()
    assert owner_view["title"] == "nightingale" and owner_view["status"] == "indexed"


def test_semantic_search_isolated(client, two_orgs):
    a, b, a_doc, _ = two_orgs
    r = client.post(f"{API}/search", headers=auth(b),
                    json={"query": "Project Nightingale satellite acquisition", "min_score": -1, "top_k": 50})
    assert all(h["document_id"] != a_doc["id"] for h in r.json()["hits"])
    assert all("Nightingale" not in h["content"] for h in r.json()["hits"])
    own = client.post(f"{API}/search", headers=auth(a), json={"query": "Project Nightingale satellite acquisition"})
    assert own.json()["hits"][0]["document_id"] == a_doc["id"]


def test_search_with_foreign_document_filter_returns_nothing(client, two_orgs):
    a, b, a_doc, _ = two_orgs
    r = client.post(f"{API}/search", headers=auth(b),
                    json={"query": "Nightingale", "document_ids": [a_doc["id"]], "min_score": -1})
    assert r.json()["hits"] == []


def test_chat_never_uses_other_org_documents(client, two_orgs):
    a, b, a_doc, _ = two_orgs
    answer = ask(client, b, "How much will Alpha Corp pay to acquire the satellite startup in Project Nightingale?")
    assert all(c["document_id"] != a_doc["id"] for c in answer["citations"])
    assert "42 million" not in answer["content"] and "vault" not in answer["content"]


def test_retrieval_layer_filters_by_org(client, two_orgs, db_session):
    a, b, a_doc, _ = two_orgs
    import uuid

    ctx_b = build_context(db_session, uuid.UUID(b["user"]["id"]), uuid.UUID(b["organization"]["id"]))
    chunks = retrieve(db_session, ctx_b, A_SECRET, top_k=50, min_score=-1.0)
    assert chunks and all(str(c.document_id) != a_doc["id"] for c in chunks)


def test_conversations_collections_members_audit_isolated(client, two_orgs):
    a, b, a_doc, _ = two_orgs
    conv = ask(client, a, "What is project Nightingale?")["conversation_id"]
    assert client.get(f"{API}/chat/conversations/{conv}/messages", headers=auth(b)).status_code == 404
    assert client.get(f"{API}/chat/conversations", headers=auth(b)).json()["total"] == 0

    col = client.post(f"{API}/collections", headers=auth(a), json={"name": "Strategy"}).json()
    assert client.get(f"{API}/collections/{col['id']}", headers=auth(b)).status_code == 404
    # B cannot add A's document to B's own collection either.
    b_col = client.post(f"{API}/collections", headers=auth(b), json={"name": "Mine"}).json()
    r = client.post(f"{API}/collections/{b_col['id']}/documents", headers=auth(b), json={"document_ids": [a_doc["id"]]})
    assert r.status_code == 404

    a_members = {m["email"] for m in client.get(f"{API}/users", headers=auth(a)).json()["items"]}
    b_members = {m["email"] for m in client.get(f"{API}/users", headers=auth(b)).json()["items"]}
    assert a_members.isdisjoint(b_members)
    assert client.get(f"{API}/users/{a['user']['id']}", headers=auth(b)).status_code == 404
    assert client.patch(f"{API}/users/{a['user']['id']}", headers=auth(b), json={"role": "employee"}).status_code == 404

    b_logs = client.get(f"{API}/audit-logs", headers=auth(b)).json()["items"]
    assert all(log["organization_id"] == b["organization"]["id"] for log in b_logs)


def test_analytics_isolated(client, two_orgs):
    a, b, _, _ = two_orgs
    ask(client, a, "What is project Nightingale?")
    ov_b = client.get(f"{API}/analytics/overview", headers=auth(b)).json()
    assert ov_b["documents"]["total"] == 1 and ov_b["questions"] == 0 and ov_b["members"] == 1


def test_member_of_both_orgs_switches_context(client):
    a = register_org(client, "Org One")
    b = register_org(client, "Org Two")
    upload(client, a, "sec.txt", SECURITY_POLICY.encode())
    shared = add_member(client, b, "employee", "shared@example.com")
    # Invite the same person into org A; accepting with existing password adds a membership.
    inv = client.post(f"{API}/invitations", headers=auth(a), json={"email": "shared@example.com", "role": "employee"}).json()
    in_a = client.post(f"{API}/invitations/accept",
                       json={"token": inv["token"], "full_name": "Shared", "password": "Str0ngPassw0rd!"}).json()
    assert in_a["organization"]["id"] == a["organization"]["id"]
    assert len(in_a["memberships"]) == 2
    # Token scoped to org B sees none of org A's documents.
    assert client.get(f"{API}/documents", headers=auth(shared)).json()["total"] == 0
    assert client.get(f"{API}/documents", headers=auth(in_a)).json()["total"] == 1
    switched = client.post(f"{API}/auth/switch-organization", headers=auth(in_a),
                           json={"organization_id": b["organization"]["id"], "refresh_token": in_a["refresh_token"]})
    assert switched.status_code == 200
    assert client.get(f"{API}/documents", headers=auth(switched.json())).json()["total"] == 0


def test_cannot_switch_into_foreign_org(client):
    a = register_org(client)
    b = register_org(client)
    r = client.post(f"{API}/auth/switch-organization", headers=auth(a),
                    json={"organization_id": b["organization"]["id"], "refresh_token": a["refresh_token"]})
    assert r.status_code == 401
