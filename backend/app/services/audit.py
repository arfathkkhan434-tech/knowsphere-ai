"""Audit-log and usage recording helpers."""
from __future__ import annotations

import logging
import uuid

from sqlalchemy.orm import Session

from app.models import AuditLog, UsageRecord
from app.security.deps import AuthContext

logger = logging.getLogger("knowsphere.audit")


def record_audit(
    db: Session,
    action: str,
    *,
    ctx: AuthContext | None = None,
    organization_id: uuid.UUID | None = None,
    user_id: uuid.UUID | None = None,
    resource_type: str | None = None,
    resource_id: str | uuid.UUID | None = None,
    details: dict | None = None,
    ip_address: str | None = None,
) -> AuditLog:
    if ctx is not None:
        organization_id = organization_id or (ctx.organization.id if ctx.organization else None)
        user_id = user_id or ctx.user.id
        ip_address = ip_address or ctx.ip_address
    entry = AuditLog(
        organization_id=organization_id,
        user_id=user_id,
        action=action,
        resource_type=resource_type,
        resource_id=str(resource_id) if resource_id else None,
        details=details or {},
        ip_address=ip_address,
    )
    db.add(entry)
    logger.info("audit action=%s resource=%s:%s", action, resource_type, resource_id)
    return entry


def record_usage(
    db: Session,
    *,
    organization_id: uuid.UUID,
    user_id: uuid.UUID | None,
    kind: str,
    provider: str | None = None,
    model: str | None = None,
    prompt_tokens: int = 0,
    completion_tokens: int = 0,
    retrieved_chunks: int = 0,
    top_score: float | None = None,
) -> UsageRecord:
    rec = UsageRecord(
        organization_id=organization_id,
        user_id=user_id,
        kind=kind,
        provider=provider,
        model=model,
        prompt_tokens=prompt_tokens,
        completion_tokens=completion_tokens,
        total_tokens=prompt_tokens + completion_tokens,
        retrieved_chunks=retrieved_chunks,
        top_score=top_score,
    )
    db.add(rec)
    return rec
