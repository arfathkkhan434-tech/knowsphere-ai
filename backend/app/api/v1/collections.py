from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, status
from sqlalchemy import delete, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.errors import ConflictError, NotFoundError
from app.models import Collection, CollectionDocument, Document
from app.repositories.documents import accessible_documents_filter
from app.schemas.document import (
    CollectionCreate,
    CollectionDocumentsUpdate,
    CollectionOut,
    CollectionUpdate,
)
from app.security.deps import AuthContext, require_permission
from app.security.permissions import Perm
from app.services.audit import record_audit

router = APIRouter(prefix="/collections", tags=["collections"])


def _get(db: Session, ctx: AuthContext, collection_id: uuid.UUID) -> Collection:
    col = db.scalar(
        select(Collection).where(Collection.id == collection_id, Collection.organization_id == ctx.org_id)
    )
    if col is None:
        raise NotFoundError("Collection not found.")
    return col


def _out(db: Session, ctx: AuthContext, col: Collection) -> CollectionOut:
    # Only expose documents the caller may access.
    doc_ids = db.scalars(
        select(Document.id)
        .join(CollectionDocument, CollectionDocument.document_id == Document.id)
        .where(CollectionDocument.collection_id == col.id, accessible_documents_filter(ctx))
    ).all()
    return CollectionOut(id=col.id, name=col.name, description=col.description, color=col.color,
                         document_count=len(doc_ids), documents=list(doc_ids), created_at=col.created_at)


@router.get("", response_model=list[CollectionOut])
def list_collections(
    ctx: AuthContext = Depends(require_permission(Perm.documents_read)),
    db: Session = Depends(get_db),
):
    cols = db.scalars(
        select(Collection).where(Collection.organization_id == ctx.org_id).order_by(Collection.name)
    ).all()
    return [_out(db, ctx, c) for c in cols]


@router.post("", response_model=CollectionOut, status_code=status.HTTP_201_CREATED)
def create_collection(
    req: CollectionCreate,
    ctx: AuthContext = Depends(require_permission(Perm.collections_manage)),
    db: Session = Depends(get_db),
):
    col = Collection(organization_id=ctx.org_id, created_by_id=ctx.user.id, **req.model_dump())
    db.add(col)
    try:
        db.flush()
    except IntegrityError as exc:
        db.rollback()
        raise ConflictError("A collection with this name already exists.") from exc
    record_audit(db, "collection.created", ctx=ctx, resource_type="collection", resource_id=col.id,
                 details={"name": col.name})
    db.commit()
    return _out(db, ctx, col)


@router.get("/{collection_id}", response_model=CollectionOut)
def get_collection(
    collection_id: uuid.UUID,
    ctx: AuthContext = Depends(require_permission(Perm.documents_read)),
    db: Session = Depends(get_db),
):
    return _out(db, ctx, _get(db, ctx, collection_id))


@router.patch("/{collection_id}", response_model=CollectionOut)
def update_collection(
    collection_id: uuid.UUID,
    req: CollectionUpdate,
    ctx: AuthContext = Depends(require_permission(Perm.collections_manage)),
    db: Session = Depends(get_db),
):
    col = _get(db, ctx, collection_id)
    for key, value in req.model_dump(exclude_unset=True).items():
        setattr(col, key, value)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise ConflictError("A collection with this name already exists.") from exc
    return _out(db, ctx, col)


@router.delete("/{collection_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_collection(
    collection_id: uuid.UUID,
    ctx: AuthContext = Depends(require_permission(Perm.collections_manage)),
    db: Session = Depends(get_db),
):
    col = _get(db, ctx, collection_id)
    db.delete(col)
    record_audit(db, "collection.deleted", ctx=ctx, resource_type="collection", resource_id=collection_id)
    db.commit()


@router.post("/{collection_id}/documents", response_model=CollectionOut)
def add_documents(
    collection_id: uuid.UUID,
    req: CollectionDocumentsUpdate,
    ctx: AuthContext = Depends(require_permission(Perm.collections_manage)),
    db: Session = Depends(get_db),
):
    col = _get(db, ctx, collection_id)
    allowed = set(db.scalars(
        select(Document.id).where(Document.id.in_(req.document_ids), accessible_documents_filter(ctx))
    ).all())
    missing = set(req.document_ids) - allowed
    if missing:
        raise NotFoundError("One or more documents were not found.")
    existing = set(db.scalars(
        select(CollectionDocument.document_id).where(CollectionDocument.collection_id == col.id)
    ).all())
    db.add_all(CollectionDocument(collection_id=col.id, document_id=d) for d in allowed - existing)
    db.commit()
    return _out(db, ctx, col)


@router.delete("/{collection_id}/documents/{document_id}", response_model=CollectionOut)
def remove_document(
    collection_id: uuid.UUID,
    document_id: uuid.UUID,
    ctx: AuthContext = Depends(require_permission(Perm.collections_manage)),
    db: Session = Depends(get_db),
):
    col = _get(db, ctx, collection_id)
    db.execute(delete(CollectionDocument).where(
        CollectionDocument.collection_id == col.id, CollectionDocument.document_id == document_id))
    db.commit()
    return _out(db, ctx, col)


@router.get("/meta/counts", response_model=dict[str, int])
def collection_counts(
    ctx: AuthContext = Depends(require_permission(Perm.documents_read)),
    db: Session = Depends(get_db),
):
    rows = db.execute(
        select(Collection.name, func.count(CollectionDocument.document_id))
        .outerjoin(CollectionDocument, CollectionDocument.collection_id == Collection.id)
        .where(Collection.organization_id == ctx.org_id)
        .group_by(Collection.name)
    ).all()
    return {name: count for name, count in rows}
