"""Organization members (employee directory, roles, activation)."""
from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.errors import NotFoundError, ValidationFailedError
from app.models import Membership, Role, User
from app.schemas.common import Page
from app.schemas.organization import MemberOut, MemberUpdate
from app.security.deps import AuthContext, require_permission
from app.security.permissions import Perm, RoleName
from app.services.audit import record_audit
from app.services.auth import get_role, revoke_refresh_tokens

router = APIRouter(prefix="/users", tags=["users"])


def _member_out(m: Membership, u: User) -> MemberOut:
    return MemberOut(
        membership_id=m.id, user_id=u.id, email=u.email, full_name=u.full_name,
        role=m.role.name, department=m.department, job_title=m.job_title,
        is_active=m.is_active and u.is_active, joined_at=m.created_at, last_login_at=u.last_login_at,
    )


@router.get("", response_model=Page[MemberOut])
def list_members(
    q: str | None = Query(default=None, max_length=100),
    role: RoleName | None = None,
    department: str | None = None,
    active: bool | None = None,
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    ctx: AuthContext = Depends(require_permission(Perm.members_read)),
    db: Session = Depends(get_db),
):
    stmt = (
        select(Membership, User)
        .join(User, User.id == Membership.user_id)
        .join(Role, Role.id == Membership.role_id)
        .where(Membership.organization_id == ctx.org_id)
    )
    if q:
        like = f"%{q.lower()}%"
        stmt = stmt.where(or_(func.lower(User.email).like(like), func.lower(User.full_name).like(like)))
    if role:
        stmt = stmt.where(Role.name == role.value)
    if department:
        stmt = stmt.where(Membership.department == department)
    if active is not None:
        stmt = stmt.where(Membership.is_active.is_(active))
    total = db.scalar(select(func.count()).select_from(stmt.subquery()))
    rows = db.execute(stmt.order_by(User.full_name).limit(limit).offset(offset)).all()
    return {"items": [_member_out(m, u) for m, u in rows], "total": total}


def _get_membership(db: Session, ctx: AuthContext, user_id: uuid.UUID) -> tuple[Membership, User]:
    row = db.execute(
        select(Membership, User)
        .join(User, User.id == Membership.user_id)
        .where(Membership.organization_id == ctx.org_id, Membership.user_id == user_id)
    ).first()
    if row is None:
        raise NotFoundError("Member not found.")
    return row[0], row[1]


@router.get("/{user_id}", response_model=MemberOut)
def get_member(
    user_id: uuid.UUID,
    ctx: AuthContext = Depends(require_permission(Perm.members_read)),
    db: Session = Depends(get_db),
):
    return _member_out(*_get_membership(db, ctx, user_id))


def _active_admin_count(db: Session, org_id: uuid.UUID) -> int:
    return db.scalar(
        select(func.count())
        .select_from(Membership)
        .join(Role, Role.id == Membership.role_id)
        .where(
            Membership.organization_id == org_id,
            Membership.is_active.is_(True),
            Role.name == RoleName.company_admin.value,
        )
    )


@router.patch("/{user_id}", response_model=MemberOut)
def update_member(
    user_id: uuid.UUID,
    req: MemberUpdate,
    ctx: AuthContext = Depends(require_permission(Perm.members_manage)),
    db: Session = Depends(get_db),
):
    membership, user = _get_membership(db, ctx, user_id)
    changes = req.model_dump(exclude_unset=True)
    was_admin = membership.role.name == RoleName.company_admin.value and membership.is_active
    demoting = (req.role is not None and req.role != RoleName.company_admin) or req.is_active is False
    if was_admin and demoting and _active_admin_count(db, ctx.org_id) <= 1:
        raise ValidationFailedError("An organization must keep at least one active Company Admin.")

    if req.role is not None and req.role.value != membership.role.name:
        old = membership.role.name
        membership.role_id = get_role(db, req.role).id
        record_audit(db, "member.role_changed", ctx=ctx, resource_type="user", resource_id=user.id,
                     details={"from": old, "to": req.role.value})
    if req.is_active is not None and req.is_active != membership.is_active:
        membership.is_active = req.is_active
        if not req.is_active:
            revoke_refresh_tokens(db, user.id)
        record_audit(db, "member.activated" if req.is_active else "member.deactivated", ctx=ctx,
                     resource_type="user", resource_id=user.id)
    for field in ("department", "job_title"):
        if field in changes:
            setattr(membership, field, changes[field])
    db.commit()
    db.refresh(membership)
    return _member_out(membership, user)


@router.get("/meta/departments", response_model=list[str])
def list_departments(
    ctx: AuthContext = Depends(require_permission(Perm.members_read)),
    db: Session = Depends(get_db),
):
    rows = db.scalars(
        select(Membership.department)
        .where(Membership.organization_id == ctx.org_id, Membership.department.is_not(None))
        .distinct()
        .order_by(Membership.department)
    ).all()
    return list(rows)
