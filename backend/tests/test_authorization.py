"""Role-based and document-level access control."""
from __future__ import annotations

from sqlalchemy import update

from app.models import User
from tests.helpers import API, LEAVE_POLICY, PASSWORD, add_member, ask, auth, register_org, upload


def test_employee_permissions(client):
    admin = register_org(client)
    emp = add_member(client, admin, "employee")
    h = auth(emp)
    r = client.post(f"{API}/documents", headers=h, files={"file": ("a.txt", b"hello world text", "text/plain")})
    assert r.status_code == 403
    assert client.get(f"{API}/users", headers=h).status_code == 403
    assert client.get(f"{API}/audit-logs", headers=h).status_code == 403
    assert client.get(f"{API}/analytics/activity", headers=h).status_code == 403
    assert client.post(f"{API}/invitations", headers=h, json={"email": "a@b.co", "role": "employee"}).status_code == 403
    assert client.put(f"{API}/organizations/current/settings", headers=h, json={}).status_code == 403
    # but can read documents, search and chat
    assert client.get(f"{API}/documents", headers=h).status_code == 200
    assert client.post(f"{API}/search", headers=h, json={"query": "leave days"}).status_code == 200
    assert client.get(f"{API}/analytics/overview", headers=h).json()["scope"] == "personal"


def test_hr_manager_permissions(client):
    admin = register_org(client)
    hr = add_member(client, admin, "hr_manager")
    h = auth(hr)
    doc = upload(client, hr, "leave.txt", LEAVE_POLICY.encode(), category="HR")
    assert doc["status"] == "indexed"
    assert client.get(f"{API}/users", headers=h).status_code == 200
    assert client.get(f"{API}/analytics/activity", headers=h).status_code == 200
    assert client.post(f"{API}/invitations", headers=h, json={"email": "a@b.co", "role": "employee"}).status_code == 403
    assert client.get(f"{API}/audit-logs", headers=h).status_code == 403


def test_employee_uploads_when_org_allows(client):
    admin = register_org(client)
    emp = add_member(client, admin, "employee")
    r = client.put(f"{API}/organizations/current/settings", headers=auth(admin), json={"allow_employee_uploads": True})
    assert r.status_code == 200
    doc = upload(client, emp, "notes.txt", b"Team notes about the quarterly planning offsite agenda.")
    assert doc["status"] == "indexed"


def test_role_change_takes_effect_immediately(client):
    admin = register_org(client)
    emp = add_member(client, admin, "employee")
    uid = emp["user"]["id"]
    assert client.get(f"{API}/users", headers=auth(emp)).status_code == 403
    r = client.patch(f"{API}/users/{uid}", headers=auth(admin), json={"role": "hr_manager"})
    assert r.status_code == 200 and r.json()["role"] == "hr_manager"
    # The same (unchanged) access token now has HR permissions: roles come from the DB.
    assert client.get(f"{API}/users", headers=auth(emp)).status_code == 200


def test_deactivated_member_is_locked_out(client):
    admin = register_org(client)
    emp = add_member(client, admin, "employee")
    r = client.patch(f"{API}/users/{emp['user']['id']}", headers=auth(admin), json={"is_active": False})
    assert r.status_code == 200
    assert client.get(f"{API}/documents", headers=auth(emp)).status_code == 401
    assert client.post(f"{API}/auth/refresh", json={"refresh_token": emp["refresh_token"]}).status_code == 401


def test_last_admin_cannot_be_demoted(client):
    admin = register_org(client)
    r = client.patch(f"{API}/users/{admin['user']['id']}", headers=auth(admin), json={"role": "employee"})
    assert r.status_code == 422


def test_document_level_role_restrictions(client):
    admin = register_org(client)
    hr = add_member(client, admin, "hr_manager")
    emp = add_member(client, admin, "employee")
    secret = upload(client, admin, "salaries.txt",
                    b"Confidential salary bands. Senior engineers earn between 140k and 180k.",
                    allowed_roles="hr_manager")
    public = upload(client, admin, "leave.txt", LEAVE_POLICY.encode())

    emp_ids = {d["id"] for d in client.get(f"{API}/documents", headers=auth(emp)).json()["items"]}
    hr_ids = {d["id"] for d in client.get(f"{API}/documents", headers=auth(hr)).json()["items"]}
    admin_ids = {d["id"] for d in client.get(f"{API}/documents", headers=auth(admin)).json()["items"]}
    assert emp_ids == {public["id"]}
    assert hr_ids == admin_ids == {public["id"], secret["id"]}

    assert client.get(f"{API}/documents/{secret['id']}", headers=auth(emp)).status_code == 404
    assert client.get(f"{API}/documents/{secret['id']}/download", headers=auth(emp)).status_code == 404
    hits = client.post(f"{API}/search", headers=auth(emp), json={"query": "salary bands senior engineers",
                                                                  "min_score": -1}).json()["hits"]
    assert all(h["document_id"] != secret["id"] for h in hits)
    answer = ask(client, emp, "What are the salary bands for senior engineers?")
    assert all(c["document_id"] != secret["id"] for c in answer["citations"])
    assert "140k" not in answer["content"]
    # HR can see it
    hr_answer = ask(client, hr, "What are the salary bands for senior engineers?")
    assert any(c["document_id"] == secret["id"] for c in hr_answer["citations"])


def test_conversations_are_private_to_owner(client):
    admin = register_org(client)
    emp = add_member(client, admin, "employee")
    upload(client, admin, "leave.txt", LEAVE_POLICY.encode())
    a = ask(client, emp, "How many annual leave days do employees get?")
    conv_id = a["conversation_id"]
    assert client.get(f"{API}/chat/conversations/{conv_id}/messages", headers=auth(admin)).status_code == 404
    assert client.post(f"{API}/chat/messages/{a['id']}/feedback", headers=auth(admin), json={"value": 1}).status_code == 404


def test_super_admin_platform_access_without_tenant_content(client, db_session):
    admin = register_org(client, email="platform@example.com")
    upload(client, admin, "leave.txt", LEAVE_POLICY.encode())
    assert client.get(f"{API}/admin/stats", headers=auth(admin)).status_code == 403
    db_session.execute(update(User).where(User.email == "platform@example.com").values(is_super_admin=True))
    db_session.commit()
    s = client.post(f"{API}/auth/login", json={"email": "platform@example.com", "password": PASSWORD}).json()
    stats = client.get(f"{API}/admin/stats", headers=auth(s)).json()
    assert stats["organizations"] == 1 and stats["documents"] == 1
    assert len(client.get(f"{API}/admin/organizations", headers=auth(s)).json()) == 1
    created = client.post(f"{API}/admin/organizations", headers=auth(s),
                          json={"name": "Beta Ltd", "admin_email": "boss@beta.example.com"}).json()
    r = client.post(f"{API}/invitations/accept", json={"token": created["admin_invitation_token"],
                                                       "full_name": "Beta Boss", "password": PASSWORD})
    assert r.status_code == 200 and r.json()["role"] == "company_admin"
