"""Public-deployment settings: registration lock, demo notice, API docs."""
from __future__ import annotations

from app.core.config import Settings, get_settings
from tests.helpers import API, PASSWORD, add_member, register_org


def test_public_config_defaults(client):
    r = client.get(f"{API}/system/public-config")
    assert r.status_code == 200
    assert r.json()["allow_public_registration"] is True


def test_registration_can_be_disabled(client, monkeypatch):
    admin = register_org(client)  # created while registration is open
    monkeypatch.setattr(get_settings(), "allow_public_registration", False)
    monkeypatch.setattr(get_settings(), "public_demo_notice", "Demo: employee@example.com")
    cfg = client.get(f"{API}/system/public-config").json()
    assert cfg == {"app_name": "KnowSphere AI", "allow_public_registration": False,
                   "public_demo_notice": "Demo: employee@example.com"}
    r = client.post(f"{API}/auth/register", json={
        "full_name": "Stranger", "email": "stranger@example.com", "password": PASSWORD,
        "organization_name": "Spam Org"})
    assert r.status_code == 403 and r.json()["error"]["code"] == "forbidden"
    # Invitations still work while public sign-up is closed.
    assert add_member(client, admin, "employee")["role"] == "employee"
    # Existing users can still sign in.
    assert client.post(f"{API}/auth/login", json={"email": admin["user"]["email"],
                                                  "password": PASSWORD}).status_code == 200


def test_api_docs_hidden_in_production():
    assert Settings(environment="production").api_docs_enabled is False
    assert Settings(environment="development").api_docs_enabled is True
    assert Settings(environment="production", enable_api_docs=True).api_docs_enabled is True
