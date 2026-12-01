"""Authentication: registration, login, JWT, refresh rotation, reset, invitations."""
from __future__ import annotations

from tests.helpers import API, PASSWORD, add_member, auth, register_org


def test_register_creates_org_and_admin(client):
    s = register_org(client, "Acme Corp", "founder@acme.example.com")
    assert s["role"] == "company_admin"
    assert s["organization"]["slug"] == "acme-corp"
    assert "members.manage" in s["permissions"]
    assert s["user"]["email"] == "founder@acme.example.com"
    assert "password_hash" not in s["user"]


def test_duplicate_email_conflict(client):
    register_org(client, email="dup@example.com")
    r = client.post(f"{API}/auth/register", json={
        "full_name": "X Y", "email": "DUP@example.com", "password": PASSWORD, "organization_name": "Other"})
    assert r.status_code == 409
    assert r.json()["error"]["code"] == "conflict"


def test_weak_password_rejected(client):
    r = client.post(f"{API}/auth/register", json={
        "full_name": "X Y", "email": "weak@example.com", "password": "password", "organization_name": "Org"})
    assert r.status_code == 422
    assert r.json()["error"]["code"] == "validation_error"


def test_login_success_and_failure(client):
    register_org(client, email="login@example.com")
    ok = client.post(f"{API}/auth/login", json={"email": "LOGIN@example.com", "password": PASSWORD})
    assert ok.status_code == 200 and ok.json()["access_token"]
    bad = client.post(f"{API}/auth/login", json={"email": "login@example.com", "password": "Wrong-pass1"})
    assert bad.status_code == 401
    unknown = client.post(f"{API}/auth/login", json={"email": "nobody@example.com", "password": PASSWORD})
    assert unknown.status_code == 401
    assert bad.json()["error"]["message"] == unknown.json()["error"]["message"]  # no user enumeration


def test_protected_endpoints_require_valid_token(client):
    assert client.get(f"{API}/auth/me").status_code == 401
    assert client.get(f"{API}/auth/me", headers={"Authorization": "Bearer not-a-jwt"}).status_code == 401
    s = register_org(client)
    # A refresh token must not be accepted as an access token.
    assert client.get(f"{API}/auth/me", headers={"Authorization": f"Bearer {s['refresh_token']}"}).status_code == 401
    me = client.get(f"{API}/auth/me", headers=auth(s))
    assert me.status_code == 200 and me.json()["role"] == "company_admin"


def test_refresh_rotation_and_reuse_detection(client):
    s = register_org(client)
    r1 = client.post(f"{API}/auth/refresh", json={"refresh_token": s["refresh_token"]})
    assert r1.status_code == 200
    # Re-using the old refresh token fails and revokes the whole token family.
    assert client.post(f"{API}/auth/refresh", json={"refresh_token": s["refresh_token"]}).status_code == 401
    assert client.post(f"{API}/auth/refresh", json={"refresh_token": r1.json()["refresh_token"]}).status_code == 401


def test_logout_revokes_refresh_token(client):
    s = register_org(client)
    assert client.post(f"{API}/auth/logout", json={"refresh_token": s["refresh_token"]}).status_code == 200
    assert client.post(f"{API}/auth/refresh", json={"refresh_token": s["refresh_token"]}).status_code == 401


def test_password_reset_flow(client):
    register_org(client, email="reset@example.com")
    r = client.post(f"{API}/auth/password-reset/request", json={"email": "reset@example.com"})
    token = r.json()["dev_token"]
    assert token
    # Unknown emails get the same message (no enumeration) and no token.
    r2 = client.post(f"{API}/auth/password-reset/request", json={"email": "ghost@example.com"})
    assert r2.json()["message"] == r.json()["message"] and r2.json()["dev_token"] is None
    new_pw = "BrandN3wPassword"
    assert client.post(f"{API}/auth/password-reset/confirm",
                       json={"token": token, "new_password": new_pw}).status_code == 200
    # Token is single-use.
    assert client.post(f"{API}/auth/password-reset/confirm",
                       json={"token": token, "new_password": new_pw}).status_code == 422
    assert client.post(f"{API}/auth/login", json={"email": "reset@example.com", "password": PASSWORD}).status_code == 401
    assert client.post(f"{API}/auth/login", json={"email": "reset@example.com", "password": new_pw}).status_code == 200


def test_email_verification(client):
    s = register_org(client)
    r = client.post(f"{API}/auth/verify-email/request", headers=auth(s))
    token = r.json()["dev_token"]
    assert client.post(f"{API}/auth/verify-email/confirm", json={"token": token}).status_code == 200
    assert client.get(f"{API}/auth/me", headers=auth(s)).json()["user"]["email_verified_at"]


def test_invitation_flow_assigns_role(client):
    admin = register_org(client)
    emp = add_member(client, admin, "employee", "new.hire@example.com")
    assert emp["role"] == "employee"
    assert emp["organization"]["id"] == admin["organization"]["id"]
    assert "members.manage" not in emp["permissions"] and "chat.use" in emp["permissions"]


def test_invitation_token_single_use_and_revocable(client):
    admin = register_org(client)
    r = client.post(f"{API}/invitations", headers=auth(admin), json={"email": "x@example.com", "role": "employee"})
    inv = r.json()
    assert client.get(f"{API}/invitations/preview", params={"token": inv["token"]}).status_code == 200
    assert client.delete(f"{API}/invitations/{inv['id']}", headers=auth(admin)).status_code == 204
    r = client.post(f"{API}/invitations/accept",
                    json={"token": inv["token"], "full_name": "X Person", "password": PASSWORD})
    assert r.status_code == 422


def test_change_password(client):
    s = register_org(client, email="cp@example.com")
    r = client.post(f"{API}/auth/change-password", headers=auth(s),
                    json={"current_password": "wrong", "new_password": "AnotherPassw0rd"})
    assert r.status_code == 422
    r = client.post(f"{API}/auth/change-password", headers=auth(s),
                    json={"current_password": PASSWORD, "new_password": "AnotherPassw0rd"})
    assert r.status_code == 200
    assert client.post(f"{API}/auth/refresh", json={"refresh_token": s["refresh_token"]}).status_code == 401
