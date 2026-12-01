"""Platform administration (Super Admin only).

Super Admins manage organizations and accounts but deliberately have no access
to organization documents or conversations - tenant content stays isolated.
"""
from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, Query, status
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.api.v1.audit_logs import filtered, serialize_logs
from app.core.config import get_settings
from app.core.database import get_db
from app.core.errors import ConflictError, NotFoundError, ValidationFailedError
from app.models import (
    AuditLog,
    Document,
    DocumentChunk,
    Invitation,
    Membership,
    Message,
    Organization,
    UsageRecord,
    User,
)
from app.security.deps import AuthContext, require_super_admin
from app.security.permissions import RoleName
from app.security.tokens import generate_opaque_token, hash_token
from app.services.audit import record_audit
from app.services.auth import get_role, revoke_refresh_tokens, slugify, unique_slug

router = APIRouter(prefix="/admin", tags=["admin"])


class OrgCreate(BaseModel):
    name: str = Field(min_length=2, max_length=200)
    industry: str | None = Field(default=None, max_length=120)
    admin_email: EmailStr


class OrgPatch(BaseModel):
    is_active: bool | None = None
    name: str | None = Field(default=None, min_length=2, max_length=200)


class UserPatch(BaseModel):
    is_active: bool | None = None
    is_super_admin: bool | None = None


@router.get("/stats")
def platform_stats(_: AuthContext = Depends(require_super_admin), db: Session = Depends(get_db)):
    count = lambda model: db.scalar(select(func.count()).select_from(model))  # noqa: E731
    return {
        "organizations": count(Organization),
        "active_organizations": db.scalar(select(func.count()).select_from(Organization)
                                          .where(Organization.is_active.is_(True))),
        "users": count(User),
        "documents": count(Document),
        "chunks": count(DocumentChunk),
        "questions": db.scalar(select(func.count()).select_from(Message).where(Message.role == "user")),
        "tokens": int(db.scalar(select(func.coalesce(func.sum(UsageRecord.total_tokens), 0)))),
    }


@router.get("/organizations")
def list_organizations(_: AuthContext = Depends(require_super_admin), db: Session = Depends(get_db)):
    members = select(Membership.organization_id, func.count().label("n")).group_by(Membership.organization_id).subquery()
    docs = select(Document.organization_id, func.count().label("n")).group_by(Document.organization_id).subquery()
    rows = db.execute(
        select(Organization, func.coalesce(members.c.n, 0), func.coalesce(docs.c.n, 0))
        .outerjoin(members, members.c.organization_id == Organization.id)
        .outerjoin(docs, docs.c.organization_id == Organization.id)
        .order_by(Organization.created_at.desc())
    ).all()
    return [
        {"id": str(o.id), "name": o.name, "slug": o.slug, "industry": o.industry, "is_active": o.is_active,
         "members": m, "documents": d, "created_at": o.created_at.isoformat()}
        for o, m, d in rows
    ]


@router.post("/organizations", status_code=status.HTTP_201_CREATED)
def create_organization(req: OrgCreate, ctx: AuthContext = Depends(require_super_admin),
                        db: Session = Depends(get_db)):
    """Create an organization and an invitation for its first Company Admin."""
    org = Organization(name=req.name.strip(), slug=unique_slug(db, slugify(req.name)),
                       industry=req.industry, settings={})
    db.add(org)
    db.flush()
    token = generate_opaque_token()
    db.add(Invitation(
        organization_id=org.id, email=req.admin_email.lower(), role_id=get_role(db, RoleName.company_admin).id,
        token_hash=hash_token(token), invited_by_id=ctx.user.id,
        expires_at=datetime.now(timezone.utc) + timedelta(days=get_settings().invitation_expire_days),
    ))
    record_audit(db, "admin.organization_created", user_id=ctx.user.id, organization_id=org.id,
                 resource_type="organization", resource_id=org.id, ip_address=ctx.ip_address)
    db.commit()
    return {"id": str(org.id), "slug": org.slug, "admin_invitation_token": token}


@router.patch("/organizations/{org_id}")
def update_organization(org_id: uuid.UUID, req: OrgPatch, ctx: AuthContext = Depends(require_super_admin),
                        db: Session = Depends(get_db)):
    org = db.get(Organization, org_id)
    if org is None:
        raise NotFoundError("Organization not found.")
    changes = req.model_dump(exclude_unset=True)
    for k, v in changes.items():
        setattr(org, k, v)
    record_audit(db, "admin.organization_updated", user_id=ctx.user.id, organization_id=org.id,
                 resource_type="organization", resource_id=org.id, details=changes, ip_address=ctx.ip_address)
    db.commit()
    return {"id": str(org.id), "name": org.name, "is_active": org.is_active}


@router.get("/users")
def list_users(
    q: str | None = Query(default=None, max_length=100),
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    _: AuthContext = Depends(require_super_admin),
    db: Session = Depends(get_db),
):
    stmt = select(User)
    if q:
        like = f"%{q.lower()}%"
        stmt = stmt.where(or_(func.lower(User.email).like(like), func.lower(User.full_name).like(like)))
    total = db.scalar(select(func.count()).select_from(stmt.subquery()))
    users = db.scalars(stmt.order_by(User.created_at.desc()).limit(limit).offset(offset)).all()
    orgs = {}
    if users:
        for m, name in db.execute(
            select(Membership, Organization.name).join(Organization, Organization.id == Membership.organization_id)
            .where(Membership.user_id.in_([u.id for u in users]))
        ).all():
            orgs.setdefault(m.user_id, []).append({"organization": name, "role": m.role.name, "active": m.is_active})
    return {
        "items": [
            {"id": str(u.id), "email": u.email, "full_name": u.full_name, "is_active": u.is_active,
             "is_super_admin": u.is_super_admin, "last_login_at": u.last_login_at.isoformat() if u.last_login_at else None,
             "created_at": u.created_at.isoformat(), "memberships": orgs.get(u.id, [])}
            for u in users
        ],
        "total": total,
    }


@router.patch("/users/{user_id}")
def update_user(user_id: uuid.UUID, req: UserPatch, ctx: AuthContext = Depends(require_super_admin),
                db: Session = Depends(get_db)):
    user = db.get(User, user_id)
    if user is None:
        raise NotFoundError("User not found.")
    if user.id == ctx.user.id and (req.is_active is False or req.is_super_admin is False):
        raise ValidationFailedError("You cannot deactivate or demote your own account.")
    changes = req.model_dump(exclude_unset=True)
    for k, v in changes.items():
        setattr(user, k, v)
    if req.is_active is False:
        revoke_refresh_tokens(db, user.id)
    record_audit(db, "admin.user_updated", user_id=ctx.user.id, resource_type="user", resource_id=user.id,
                 details=changes, ip_address=ctx.ip_address)
    db.commit()
    return {"id": str(user.id), "is_active": user.is_active, "is_super_admin": user.is_super_admin}


@router.get("/activity")
def platform_activity(
    action: str | None = Query(default=None, max_length=60),
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    _: AuthContext = Depends(require_super_admin),
    db: Session = Depends(get_db),
):
    return serialize_logs(db, filtered(select(AuditLog), action, None, None), limit, offset)


@router.post("/organizations/{org_id}/members", status_code=status.HTTP_201_CREATED)
def add_existing_user(org_id: uuid.UUID, email: EmailStr, role: RoleName = RoleName.employee,
                      ctx: AuthContext = Depends(require_super_admin), db: Session = Depends(get_db)):
    org = db.get(Organization, org_id)
    user = db.scalar(select(User).where(func.lower(User.email) == email.lower()))
    if org is None or user is None:
        raise NotFoundError("Organization or user not found.")
    if db.scalar(select(Membership.id).where(Membership.user_id == user.id, Membership.organization_id == org.id)):
        raise ConflictError("User is already a member of this organization.")
    db.add(Membership(user_id=user.id, organization_id=org.id, role_id=get_role(db, role).id))
    record_audit(db, "admin.member_added", user_id=ctx.user.id, organization_id=org.id,
                 resource_type="user", resource_id=user.id, details={"role": role.value})
    db.commit()
    return {"message": "Member added."}
