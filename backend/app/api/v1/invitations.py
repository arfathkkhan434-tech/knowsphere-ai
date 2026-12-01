from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, Request, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.database import get_db
from app.core.errors import ConflictError, NotFoundError
from app.integrations.email import get_email_sender
from app.models import Invitation, Membership, Organization, User
from app.schemas.auth import SessionResponse
from app.schemas.organization import (
    AcceptInvitationRequest,
    InvitationCreate,
    InvitationCreated,
    InvitationOut,
    InvitationPreview,
)
from app.security.deps import AuthContext, client_ip, require_permission
from app.security.permissions import Perm
from app.security.tokens import generate_opaque_token, hash_token
from app.services import auth as auth_service
from app.services.audit import record_audit

router = APIRouter(prefix="/invitations", tags=["invitations"])


def _status(inv: Invitation) -> str:
    if inv.accepted_at:
        return "accepted"
    if inv.revoked_at:
        return "revoked"
    if inv.expires_at < datetime.now(timezone.utc):
        return "expired"
    return "pending"


def _out(inv: Invitation, token: str | None = None) -> dict:
    data = {
        "id": inv.id, "email": inv.email, "role": inv.role.name, "department": inv.department,
        "expires_at": inv.expires_at, "accepted_at": inv.accepted_at, "revoked_at": inv.revoked_at,
        "created_at": inv.created_at, "status": _status(inv),
    }
    if token:
        data["token"] = token
    return data


@router.get("", response_model=list[InvitationOut])
def list_invitations(
    ctx: AuthContext = Depends(require_permission(Perm.members_manage)),
    db: Session = Depends(get_db),
):
    rows = db.scalars(
        select(Invitation).where(Invitation.organization_id == ctx.org_id)
        .order_by(Invitation.created_at.desc()).limit(500)
    ).all()
    return [_out(i) for i in rows]


@router.post("", response_model=InvitationCreated, status_code=status.HTTP_201_CREATED)
def create_invitation(
    req: InvitationCreate,
    ctx: AuthContext = Depends(require_permission(Perm.members_manage)),
    db: Session = Depends(get_db),
):
    email = req.email.strip().lower()
    already_member = db.scalar(
        select(Membership.id).join(User, User.id == Membership.user_id)
        .where(Membership.organization_id == ctx.org_id, func.lower(User.email) == email)
    )
    if already_member:
        raise ConflictError("This person is already a member of the organization.")
    now = datetime.now(timezone.utc)
    pending = db.scalars(
        select(Invitation).where(
            Invitation.organization_id == ctx.org_id, Invitation.email == email,
            Invitation.accepted_at.is_(None), Invitation.revoked_at.is_(None),
        )
    ).all()
    for p in pending:  # re-inviting supersedes earlier pending invitations
        p.revoked_at = now
    token = generate_opaque_token()
    inv = Invitation(
        organization_id=ctx.org_id, email=email, role_id=auth_service.get_role(db, req.role).id,
        department=req.department, token_hash=hash_token(token), invited_by_id=ctx.user.id,
        expires_at=now + timedelta(days=get_settings().invitation_expire_days),
    )
    db.add(inv)
    db.flush()
    record_audit(db, "member.invited", ctx=ctx, resource_type="invitation", resource_id=inv.id,
                 details={"role": req.role.value, "email_domain": email.split("@")[-1]})
    db.commit()
    db.refresh(inv)
    get_email_sender().send(email, f"You're invited to {ctx.organization.name} on KnowSphere AI",
                            f"Accept your invitation with code: {token}")
    return _out(inv, token)


@router.delete("/{invitation_id}", status_code=status.HTTP_204_NO_CONTENT)
def revoke_invitation(
    invitation_id: uuid.UUID,
    ctx: AuthContext = Depends(require_permission(Perm.members_manage)),
    db: Session = Depends(get_db),
):
    inv = db.scalar(
        select(Invitation).where(Invitation.id == invitation_id, Invitation.organization_id == ctx.org_id)
    )
    if inv is None:
        raise NotFoundError("Invitation not found.")
    if inv.accepted_at is None and inv.revoked_at is None:
        inv.revoked_at = datetime.now(timezone.utc)
        record_audit(db, "invitation.revoked", ctx=ctx, resource_type="invitation", resource_id=inv.id)
        db.commit()


@router.get("/preview", response_model=InvitationPreview)
def preview_invitation(token: str, db: Session = Depends(get_db)):
    """Public: show which organization an invitation token is for."""
    inv = auth_service.find_invitation(db, token)
    org = db.get(Organization, inv.organization_id)
    return {"organization_name": org.name, "email": inv.email, "role": inv.role.name,
            "expires_at": inv.expires_at}


@router.post("/accept", response_model=SessionResponse)
def accept_invitation(req: AcceptInvitationRequest, request: Request, db: Session = Depends(get_db)):
    """Public: accept an invitation, creating the account if needed."""
    return auth_service.accept_invitation(db, req.token, req.full_name, req.password, client_ip(request))
