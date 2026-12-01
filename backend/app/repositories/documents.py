"""Tenant-scoped document queries.

All document/chunk reads go through `accessible_documents_filter`, which enforces
organization isolation AND document-level role restrictions inside SQL.
"""
from __future__ import annotations

import uuid

from sqlalchemy import ColumnElement, and_, func, or_, select
from sqlalchemy.orm import Session

from app.core.errors import NotFoundError
from app.models import Document
from app.security.deps import AuthContext


def accessible_documents_filter(ctx: AuthContext) -> ColumnElement[bool]:
    org_clause = Document.organization_id == ctx.org_id
    if ctx.has_unrestricted_document_access:
        return org_clause
    role = ctx.role or ""
    return and_(
        org_clause,
        or_(
            func.cardinality(Document.allowed_roles) == 0,
            Document.allowed_roles.any(role),
        ),
    )


def get_accessible_document(db: Session, ctx: AuthContext, document_id: uuid.UUID) -> Document:
    doc = db.scalar(
        select(Document).where(Document.id == document_id, accessible_documents_filter(ctx))
    )
    if doc is None:
        # Same response whether the document doesn't exist or belongs to another
        # tenant, so existence is never leaked across organizations.
        raise NotFoundError("Document not found.")
    return doc
