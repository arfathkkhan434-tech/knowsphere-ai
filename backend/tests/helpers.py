"""Reusable API helpers for tests (synthetic data only)."""
from __future__ import annotations

import io
import uuid

API = "/api/v1"
PASSWORD = "Str0ngPassw0rd!"


def auth(session: dict) -> dict:
    return {"Authorization": f"Bearer {session['access_token']}"}


def register_org(client, org_name: str | None = None, email: str | None = None) -> dict:
    suffix = uuid.uuid4().hex[:6]
    r = client.post(
        f"{API}/auth/register",
        json={
            "full_name": "Admin User",
            "email": email or f"admin-{suffix}@example.com",
            "password": PASSWORD,
            "organization_name": org_name or f"Org {suffix}",
        },
    )
    assert r.status_code == 201, r.text
    return r.json()


def add_member(client, admin_session: dict, role: str, email: str | None = None) -> dict:
    email = email or f"{role}-{uuid.uuid4().hex[:6]}@example.com"
    r = client.post(f"{API}/invitations", headers=auth(admin_session), json={"email": email, "role": role})
    assert r.status_code == 201, r.text
    token = r.json()["token"]
    r = client.post(
        f"{API}/invitations/accept",
        json={"token": token, "full_name": f"{role.title()} Person", "password": PASSWORD},
    )
    assert r.status_code == 200, r.text
    return r.json()


def upload(client, session: dict, filename: str, content: bytes, **form) -> dict:
    files = {"file": (filename, io.BytesIO(content), "application/octet-stream")}
    r = client.post(f"{API}/documents", headers=auth(session), files=files, data=form)
    assert r.status_code == 201, r.text
    doc = r.json()
    # Inline processing runs as a background task within the request lifecycle.
    return client.get(f"{API}/documents/{doc['id']}", headers=auth(session)).json()


def ask(client, session: dict, question: str, conversation_id: str | None = None) -> dict:
    if conversation_id is None:
        conversation_id = client.post(f"{API}/chat/conversations", headers=auth(session), json={}).json()["id"]
    r = client.post(
        f"{API}/chat/conversations/{conversation_id}/messages",
        headers=auth(session),
        json={"question": question},
    )
    assert r.status_code == 200, r.text
    return r.json()


def make_pdf(pages: list[str]) -> bytes:
    import pymupdf

    doc = pymupdf.open()
    for text in pages:
        page = doc.new_page()
        page.insert_textbox(pymupdf.Rect(50, 50, 550, 800), text, fontsize=11)
    data = doc.tobytes()
    doc.close()
    return data


def make_docx(paragraphs: list[str], heading: str | None = None) -> bytes:
    import docx

    d = docx.Document()
    if heading:
        d.add_heading(heading, level=1)
    for p in paragraphs:
        d.add_paragraph(p)
    buf = io.BytesIO()
    d.save(buf)
    return buf.getvalue()


LEAVE_POLICY = (
    "Annual Leave Policy. Full-time employees receive 24 days of paid annual leave per "
    "calendar year. Up to 5 unused annual leave days may be carried over to the next year. "
    "Leave requests must be submitted at least two weeks in advance through the HR portal."
)
SECURITY_POLICY = (
    "Information Security Policy. Passwords must be at least 14 characters and rotated "
    "every 180 days. Multi-factor authentication is mandatory for all remote access to "
    "company systems. Lost laptops must be reported to the security team within 1 hour."
)
