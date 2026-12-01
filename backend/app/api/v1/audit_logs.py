from __future__ import annotations

import uuid
from datetime import datetime

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.models import AuditLog, User
from app.security.deps import AuthContext, require_permission
from app.security.permissions import Perm

router = APIRouter(prefix="/audit-logs", tags=["audit-logs"])


def serialize_logs(db: Session, stmt, limit: int, offset: int) -> dict:
    total = db.scalar(select(func.count()).select_from(stmt.subquery()))
    rows = db.execute(
        stmt.add_columns(User.email, User.full_name)
        .outerjoin(User, User.id == AuditLog.user_id)
        .order_by(AuditLog.created_at.desc()).limit(limit).offset(offset)
    ).all()
    items = [
        {
            "id": str(log.id), "created_at": log.created_at.isoformat(), "action": log.action,
            "user_id": str(log.user_id) if log.user_id else None, "user_email": email, "user_name": name,
            "resource_type": log.resource_type, "resource_id": log.resource_id,
            "details": log.details, "ip_address": log.ip_address,
            "organization_id": str(log.organization_id) if log.organization_id else None,
        }
        for log, email, name in rows
    ]
    return {"items": items, "total": total}


def filtered(stmt, action: str | None, user_id: uuid.UUID | None, since: datetime | None):
    if action:
        stmt = stmt.where(AuditLog.action.like(f"{action}%"))
    if user_id:
        stmt = stmt.where(AuditLog.user_id == user_id)
    if since:
        stmt = stmt.where(AuditLog.created_at >= since)
    return stmt


@router.get("")
def list_audit_logs(
    action: str | None = Query(default=None, max_length=60),
    user_id: uuid.UUID | None = None,
    since: datetime | None = None,
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    ctx: AuthContext = Depends(require_permission(Perm.audit_view)),
    db: Session = Depends(get_db),
):
    stmt = select(AuditLog).where(AuditLog.organization_id == ctx.org_id)
    return serialize_logs(db, filtered(stmt, action, user_id, since), limit, offset)


@router.get("/actions", response_model=list[str])
def list_actions(
    ctx: AuthContext = Depends(require_permission(Perm.audit_view)),
    db: Session = Depends(get_db),
):
    return list(db.scalars(
        select(AuditLog.action).where(AuditLog.organization_id == ctx.org_id).distinct().order_by(AuditLog.action)
    ).all())
