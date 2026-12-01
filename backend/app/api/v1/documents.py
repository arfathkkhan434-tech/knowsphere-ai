from __future__ import annotations

import hashlib
import uuid
from urllib.parse import quote

from fastapi import APIRouter, BackgroundTasks, Depends, File, Form, Query, UploadFile, status
from fastapi.responses import Response
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.database import get_db
from app.core.errors import ConflictError, PermissionDeniedError, ValidationFailedError
from app.document_processing.validation import (
    ALLOWED_EXTENSIONS,
    get_extension,
    safe_display_filename,
    validate_content,
)
from app.integrations.storage import get_storage, make_storage_key
from app.models import Document, DocumentChunk, DocumentStatus
from app.repositories.documents import accessible_documents_filter, get_accessible_document
from app.schemas.common import Page
from app.schemas.document import ChunkOut, DocumentOut, DocumentUpdate, _clean_tags
from app.security.deps import AuthContext, require_org_context, require_permission
from app.security.permissions import Perm, RoleName
from app.services.audit import record_audit
from app.workers.dispatch import enqueue_processing

router = APIRouter(prefix="/documents", tags=["documents"])


def _split_csv(value: str | None) -> list[str]:
    return [v.strip() for v in (value or "").split(",") if v.strip()]


def _can_upload(ctx: AuthContext) -> bool:
    return ctx.has(Perm.documents_upload) or bool(
        (ctx.organization.settings or {}).get("allow_employee_uploads")
    )


@router.get("", response_model=Page[DocumentOut])
def list_documents(
    q: str | None = Query(default=None, max_length=200),
    status_filter: DocumentStatus | None = Query(default=None, alias="status"),
    category: str | None = None,
    tag: str | None = None,
    limit: int = Query(default=50, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    ctx: AuthContext = Depends(require_permission(Perm.documents_read)),
    db: Session = Depends(get_db),
):
    stmt = select(Document).where(accessible_documents_filter(ctx))
    if q:
        like = f"%{q.lower()}%"
        stmt = stmt.where(or_(func.lower(Document.title).like(like),
                              func.lower(Document.original_filename).like(like)))
    if status_filter:
        stmt = stmt.where(Document.status == status_filter)
    if category:
        stmt = stmt.where(Document.category == category)
    if tag:
        stmt = stmt.where(Document.tags.any(tag.lower()))
    total = db.scalar(select(func.count()).select_from(stmt.subquery()))
    items = db.scalars(stmt.order_by(Document.created_at.desc()).limit(limit).offset(offset)).all()
    return {"items": items, "total": total}


@router.get("/categories", response_model=list[str])
def list_categories(
    ctx: AuthContext = Depends(require_permission(Perm.documents_read)),
    db: Session = Depends(get_db),
):
    rows = db.scalars(
        select(Document.category).where(accessible_documents_filter(ctx), Document.category.is_not(None))
        .distinct().order_by(Document.category)
    ).all()
    return list(rows)


@router.post("", response_model=DocumentOut, status_code=status.HTTP_201_CREATED)
def upload_document(
    background: BackgroundTasks,
    file: UploadFile = File(...),
    title: str | None = Form(default=None, max_length=300),
    category: str | None = Form(default=None, max_length=100),
    description: str | None = Form(default=None, max_length=5000),
    tags: str | None = Form(default=None, description="Comma-separated tags"),
    allowed_roles: str | None = Form(
        default=None, description="Comma-separated roles; empty = whole organization"
    ),
    ctx: AuthContext = Depends(require_org_context),
    db: Session = Depends(get_db),
):
    if not _can_upload(ctx):
        raise PermissionDeniedError("You do not have permission to upload documents.")
    settings = get_settings()
    filename = safe_display_filename(file.filename)
    extension = get_extension(filename)
    data = file.file.read(settings.max_upload_bytes + 1)
    validate_content(data, extension, settings.max_upload_bytes)

    try:
        roles = [RoleName(r).value for r in _split_csv(allowed_roles)]
    except ValueError as exc:
        raise ValidationFailedError(f"Unknown role in allowed_roles: {exc}") from exc

    sha256 = hashlib.sha256(data).hexdigest()
    existing = db.scalar(
        select(Document).where(Document.organization_id == ctx.org_id, Document.sha256 == sha256)
    )
    if existing is not None:
        raise ConflictError(
            f"This file has already been uploaded as '{existing.title}'.",
            details={"document_id": str(existing.id)},
        )

    key = make_storage_key(ctx.org_id, extension)
    get_storage().save(key, data)
    doc = Document(
        organization_id=ctx.org_id,
        uploaded_by_id=ctx.user.id,
        title=(title or "").strip() or filename.rsplit(".", 1)[0],
        original_filename=filename,
        file_extension=extension,
        content_type=ALLOWED_EXTENSIONS[extension],
        size_bytes=len(data),
        sha256=sha256,
        storage_key=key,
        status=DocumentStatus.uploaded,
        category=(category or "").strip() or None,
        description=(description or "").strip() or None,
        tags=_clean_tags(_split_csv(tags)) or [],
        allowed_roles=roles,
    )
    db.add(doc)
    db.flush()
    record_audit(db, "document.uploaded", ctx=ctx, resource_type="document", resource_id=doc.id,
                 details={"filename": filename, "size": len(data)})
    db.commit()
    db.refresh(doc)
    enqueue_processing(doc.id, background)
    return doc


@router.get("/{document_id}", response_model=DocumentOut)
def get_document(
    document_id: uuid.UUID,
    ctx: AuthContext = Depends(require_permission(Perm.documents_read)),
    db: Session = Depends(get_db),
):
    return get_accessible_document(db, ctx, document_id)


@router.patch("/{document_id}", response_model=DocumentOut)
def update_document(
    document_id: uuid.UUID,
    req: DocumentUpdate,
    ctx: AuthContext = Depends(require_permission(Perm.documents_manage)),
    db: Session = Depends(get_db),
):
    doc = get_accessible_document(db, ctx, document_id)
    changes = req.model_dump(exclude_unset=True)
    if "allowed_roles" in changes:
        changes["allowed_roles"] = [r.value if hasattr(r, "value") else r for r in (req.allowed_roles or [])]
    for key, value in changes.items():
        setattr(doc, key, value)
    record_audit(db, "document.updated", ctx=ctx, resource_type="document", resource_id=doc.id,
                 details={"fields": sorted(changes)})
    db.commit()
    db.refresh(doc)
    return doc


@router.delete("/{document_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_document(
    document_id: uuid.UUID,
    ctx: AuthContext = Depends(require_permission(Perm.documents_manage)),
    db: Session = Depends(get_db),
):
    doc = get_accessible_document(db, ctx, document_id)
    key, title = doc.storage_key, doc.title
    db.delete(doc)
    record_audit(db, "document.deleted", ctx=ctx, resource_type="document", resource_id=document_id,
                 details={"title": title})
    db.commit()
    get_storage().delete(key)


@router.post("/{document_id}/reindex", response_model=DocumentOut)
def reindex_document(
    document_id: uuid.UUID,
    background: BackgroundTasks,
    ctx: AuthContext = Depends(require_permission(Perm.documents_manage)),
    db: Session = Depends(get_db),
):
    doc = get_accessible_document(db, ctx, document_id)
    if doc.status == DocumentStatus.processing:
        raise ConflictError("This document is already being processed.")
    doc.status = DocumentStatus.uploaded
    doc.error_message = None
    record_audit(db, "document.reindex_requested", ctx=ctx, resource_type="document", resource_id=doc.id)
    db.commit()
    db.refresh(doc)
    enqueue_processing(doc.id, background)
    return doc


@router.get("/{document_id}/chunks", response_model=Page[ChunkOut])
def list_chunks(
    document_id: uuid.UUID,
    limit: int = Query(default=20, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    ctx: AuthContext = Depends(require_permission(Perm.documents_read)),
    db: Session = Depends(get_db),
):
    doc = get_accessible_document(db, ctx, document_id)
    base = select(DocumentChunk).where(DocumentChunk.document_id == doc.id)
    total = db.scalar(select(func.count()).select_from(base.subquery()))
    items = db.scalars(base.order_by(DocumentChunk.chunk_index).limit(limit).offset(offset)).all()
    return {"items": items, "total": total}


@router.get("/{document_id}/download")
def download_document(
    document_id: uuid.UUID,
    ctx: AuthContext = Depends(require_permission(Perm.documents_read)),
    db: Session = Depends(get_db),
):
    doc = get_accessible_document(db, ctx, document_id)
    data = get_storage().read(doc.storage_key)
    ascii_name = doc.original_filename.encode("ascii", "ignore").decode().replace('"', "") or "document"
    disposition = f"attachment; filename=\"{ascii_name}\"; filename*=UTF-8''{quote(doc.original_filename)}"
    return Response(
        content=data,
        media_type=doc.content_type or "application/octet-stream",
        headers={"Content-Disposition": disposition,
                 "X-Content-Type-Options": "nosniff"},
    )
