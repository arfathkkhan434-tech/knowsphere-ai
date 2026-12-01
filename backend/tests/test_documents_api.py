"""Document upload, indexing, metadata, duplicates, deletion, re-indexing."""
from __future__ import annotations

import pytest
from sqlalchemy import func, select

from app.core.config import get_settings
from app.integrations.storage import get_storage
from app.models import Document, DocumentChunk
from tests.helpers import API, LEAVE_POLICY, auth, make_docx, make_pdf, register_org, upload


@pytest.fixture
def admin(client):
    return register_org(client)


def test_upload_txt_indexes_with_metadata(client, admin):
    doc = upload(client, admin, "Leave Policy.txt", LEAVE_POLICY.encode(), category="HR",
                 tags="Leave, HR, leave", description="Annual leave rules", title="Leave Policy 2026")
    assert doc["status"] == "indexed"
    assert doc["title"] == "Leave Policy 2026"
    assert doc["tags"] == ["leave", "hr"]
    assert doc["chunk_count"] >= 1 and doc["embedding_model"] == "hash-384"
    assert doc["error_message"] is None


def test_upload_pdf_tracks_pages(client, admin, db_session):
    pdf = make_pdf(["Page one: remote work requires manager approval. " * 5,
                    "Page two: home office stipend is 500 dollars per year. " * 5])
    doc = upload(client, admin, "wfh.pdf", pdf)
    assert doc["status"] == "indexed" and doc["page_count"] == 2
    pages = set(db_session.scalars(select(DocumentChunk.page_number).where(
        DocumentChunk.document_id == doc["id"])).all())
    assert pages == {1, 2}


@pytest.mark.parametrize("name,maker", [
    ("benefits.docx", lambda: make_docx(["Dental and vision insurance are fully covered."] * 5, "Benefits")),
    ("guide.md", lambda: b"# Onboarding\n\nNew hires receive a laptop on day one.\n\n## IT\nVPN is required."),
    ("holidays.csv", lambda: b"holiday,date\nNew Year,2026-01-01\nIndependence Day,2026-07-04\n"),
])
def test_upload_other_formats(client, admin, name, maker):
    assert upload(client, admin, name, maker())["status"] == "indexed"


def test_embeddings_stored_in_pgvector(client, admin, db_session):
    doc = upload(client, admin, "leave.txt", LEAVE_POLICY.encode())
    chunk = db_session.scalars(select(DocumentChunk).where(DocumentChunk.document_id == doc["id"])).first()
    assert len(chunk.embedding) == get_settings().embedding_dim
    assert str(chunk.organization_id) == admin["organization"]["id"]


def test_duplicate_upload_detected(client, admin):
    first = upload(client, admin, "leave.txt", LEAVE_POLICY.encode())
    r = client.post(f"{API}/documents", headers=auth(admin),
                    files={"file": ("copy-of-leave.txt", LEAVE_POLICY.encode(), "text/plain")})
    assert r.status_code == 409
    assert r.json()["error"]["details"]["document_id"] == first["id"]


def test_same_file_allowed_in_different_orgs(client, admin):
    other = register_org(client)
    upload(client, admin, "leave.txt", LEAVE_POLICY.encode())
    assert upload(client, other, "leave.txt", LEAVE_POLICY.encode())["status"] == "indexed"


@pytest.mark.parametrize("name,content,code", [
    ("malware.exe", b"MZ....", 422),
    ("fake.pdf", b"this is not really a pdf", 422),
    ("empty.txt", b"", 422),
])
def test_invalid_uploads_rejected(client, admin, name, content, code):
    r = client.post(f"{API}/documents", headers=auth(admin), files={"file": (name, content, "application/octet-stream")})
    assert r.status_code == code
    assert r.json()["error"]["code"] == "validation_error"


def test_oversized_upload_rejected(client, admin, monkeypatch):
    monkeypatch.setattr(get_settings(), "max_upload_mb", 1)
    r = client.post(f"{API}/documents", headers=auth(admin),
                    files={"file": ("big.txt", b"a " * (600 * 1024), "text/plain")})
    assert r.status_code == 422 and "maximum" in r.json()["error"]["message"]


def test_path_traversal_filename_is_neutralised(client, admin, db_session):
    doc = upload(client, admin, "../../../../etc/evil.txt", b"Harmless content about the cafeteria menu.")
    assert doc["original_filename"] == "evil.txt"
    stored = db_session.get(Document, doc["id"]).storage_key
    assert ".." not in stored and stored.startswith(admin["organization"]["id"] + "/")


def test_image_only_pdf_fails_gracefully(client, admin):
    doc = upload(client, admin, "scan.pdf", make_pdf([""]))
    assert doc["status"] == "failed"
    assert "No extractable text" in doc["error_message"]


def test_update_metadata_and_permissions(client, admin):
    doc = upload(client, admin, "leave.txt", LEAVE_POLICY.encode())
    r = client.patch(f"{API}/documents/{doc['id']}", headers=auth(admin),
                     json={"category": "Policies", "tags": ["Leave"], "allowed_roles": ["hr_manager"]})
    assert r.status_code == 200
    assert r.json()["category"] == "Policies" and r.json()["allowed_roles"] == ["hr_manager"]
    bad = client.patch(f"{API}/documents/{doc['id']}", headers=auth(admin), json={"allowed_roles": ["root"]})
    assert bad.status_code == 422


def test_delete_removes_chunks_and_file(client, admin, db_session):
    doc = upload(client, admin, "leave.txt", LEAVE_POLICY.encode())
    key = db_session.get(Document, doc["id"]).storage_key
    assert get_storage().read(key)
    assert client.delete(f"{API}/documents/{doc['id']}", headers=auth(admin)).status_code == 204
    db_session.expire_all()
    assert db_session.scalar(select(func.count()).select_from(DocumentChunk)
                             .where(DocumentChunk.document_id == doc["id"])) == 0
    with pytest.raises(FileNotFoundError):
        get_storage().read(key)
    assert client.get(f"{API}/documents/{doc['id']}", headers=auth(admin)).status_code == 404


def test_reindex_replaces_chunks(client, admin, db_session):
    doc = upload(client, admin, "leave.txt", LEAVE_POLICY.encode())
    before = set(db_session.scalars(select(DocumentChunk.id).where(DocumentChunk.document_id == doc["id"])).all())
    r = client.post(f"{API}/documents/{doc['id']}/reindex", headers=auth(admin))
    assert r.status_code == 200
    refreshed = client.get(f"{API}/documents/{doc['id']}", headers=auth(admin)).json()
    assert refreshed["status"] == "indexed" and refreshed["chunk_count"] == doc["chunk_count"]
    after = set(db_session.scalars(select(DocumentChunk.id).where(DocumentChunk.document_id == doc["id"])).all())
    assert before.isdisjoint(after)


def test_chunks_and_download_endpoints(client, admin):
    doc = upload(client, admin, "leave.txt", LEAVE_POLICY.encode())
    chunks = client.get(f"{API}/documents/{doc['id']}/chunks", headers=auth(admin)).json()
    assert chunks["total"] == doc["chunk_count"] and "Annual Leave" in chunks["items"][0]["content"]
    dl = client.get(f"{API}/documents/{doc['id']}/download", headers=auth(admin))
    assert dl.status_code == 200 and dl.content == LEAVE_POLICY.encode()


def test_list_filters(client, admin):
    upload(client, admin, "leave.txt", LEAVE_POLICY.encode(), category="HR", tags="leave")
    upload(client, admin, "menu.txt", b"The cafeteria serves lunch from noon to two pm daily.", category="Facilities")
    h = auth(admin)
    assert client.get(f"{API}/documents", headers=h, params={"category": "HR"}).json()["total"] == 1
    assert client.get(f"{API}/documents", headers=h, params={"tag": "leave"}).json()["total"] == 1
    assert client.get(f"{API}/documents", headers=h, params={"q": "menu"}).json()["total"] == 1
    assert client.get(f"{API}/documents", headers=h, params={"status": "indexed"}).json()["total"] == 2


def test_collections_crud(client, admin):
    d1 = upload(client, admin, "leave.txt", LEAVE_POLICY.encode())
    h = auth(admin)
    col = client.post(f"{API}/collections", headers=h, json={"name": "HR Policies", "color": "#6366f1"}).json()
    assert client.post(f"{API}/collections", headers=h, json={"name": "HR Policies"}).status_code == 409
    col = client.post(f"{API}/collections/{col['id']}/documents", headers=h, json={"document_ids": [d1["id"]]}).json()
    assert col["document_count"] == 1
    hits = client.post(f"{API}/search", headers=h, json={"query": "annual leave", "collection_id": col["id"]}).json()
    assert hits["hits"] and all(x["document_id"] == d1["id"] for x in hits["hits"])
    col = client.delete(f"{API}/collections/{col['id']}/documents/{d1['id']}", headers=h).json()
    assert col["document_count"] == 0
    assert client.delete(f"{API}/collections/{col['id']}", headers=h).status_code == 204
