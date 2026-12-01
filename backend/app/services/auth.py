"""Authentication workflows: registration, login, token rotation, password reset,
email verification and invitation acceptance."""
from __future__ import annotations

import re
import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.errors import AuthError, ConflictError, NotFoundError, ValidationFailedError
from app.integrations.email import get_email_sender
from app.models import AuthToken, Invitation, Membership, Organization, Role, User
from app.schemas.auth import RegisterRequest
from app.security.deps import build_context
from app.security.passwords import hash_password, needs_rehash, verify_password
from app.security.permissions import RoleName, permissions_for
from app.security.tokens import (
    ACCESS,
    REFRESH,
    create_token,
    decode_token,
    generate_opaque_token,
    hash_token,
)
from app.services.audit import record_audit

PURPOSE_REFRESH = "refresh"
PURPOSE_RESET = "password_reset"
PURPOSE_VERIFY = "email_verify"

# Pre-computed hash so failed logins for unknown emails take similar time.
_DUMMY_HASH = hash_password("timing-equalizer-Password1")


def _now() -> datetime:
    return datetime.now(timezone.utc)


def normalize_email(email: str) -> str:
    return email.strip().lower()


def get_role(db: Session, name: str | RoleName) -> Role:
    role = db.scalar(select(Role).where(Role.name == str(name)))
    if role is None:
        raise NotFoundError(f"Role '{name}' is not configured. Run database migrations.")
    return role


def slugify(value: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", value.lower()).strip("-")[:60]
    return slug if len(slug) >= 3 else f"org-{uuid.uuid4().hex[:6]}"


def unique_slug(db: Session, base: str) -> str:
    slug, n = base, 1
    while db.scalar(select(Organization.id).where(Organization.slug == slug)):
        n += 1
        slug = f"{base[:55]}-{n}"
    return slug


def memberships_for(db: Session, user: User) -> list[dict]:
    rows = db.execute(
        select(Membership, Organization)
        .join(Organization, Organization.id == Membership.organization_id)
        .where(
            Membership.user_id == user.id,
            Membership.is_active.is_(True),
            Organization.is_active.is_(True),
        )
        .order_by(Membership.created_at)
    ).all()
    return [
        {
            "organization": {"id": org.id, "name": org.name, "slug": org.slug},
            "role": m.role.name,
        }
        for m, org in rows
    ]


def issue_session(db: Session, user: User, organization_id: uuid.UUID | None) -> dict:
    ctx = build_context(db, user.id, organization_id)
    access, _ = create_token(user.id, organization_id, ACCESS)
    refresh, payload = create_token(user.id, organization_id, REFRESH)
    db.add(
        AuthToken(
            user_id=user.id,
            purpose=PURPOSE_REFRESH,
            token_hash=hash_token(payload.jti),
            expires_at=payload.expires_at,
        )
    )
    db.commit()
    org = ctx.organization
    return {
        "access_token": access,
        "refresh_token": refresh,
        "token_type": "bearer",
        "expires_in": get_settings().access_token_expire_minutes * 60,
        "user": user,
        "organization": {"id": org.id, "name": org.name, "slug": org.slug} if org else None,
        "role": ctx.role,
        "permissions": sorted(p.value for p in ctx.permissions),
        "memberships": memberships_for(db, user),
    }


def register(db: Session, req: RegisterRequest, ip: str | None) -> dict:
    email = normalize_email(req.email)
    if db.scalar(select(User.id).where(func.lower(User.email) == email)):
        raise ConflictError("An account with this email already exists.")
    slug = req.organization_slug or slugify(req.organization_name)
    if req.organization_slug and db.scalar(select(Organization.id).where(Organization.slug == slug)):
        raise ConflictError("This organization URL is already taken.")
    slug = unique_slug(db, slug)

    org = Organization(name=req.organization_name.strip(), slug=slug, industry=req.industry, settings={})
    user = User(email=email, full_name=req.full_name.strip(), password_hash=hash_password(req.password))
    db.add_all([org, user])
    db.flush()
    db.add(
        Membership(user_id=user.id, organization_id=org.id, role_id=get_role(db, RoleName.company_admin).id)
    )
    record_audit(db, "organization.created", organization_id=org.id, user_id=user.id,
                 resource_type="organization", resource_id=org.id, ip_address=ip,
                 details={"name": org.name})
    record_audit(db, "user.registered", organization_id=org.id, user_id=user.id,
                 resource_type="user", resource_id=user.id, ip_address=ip)
    db.commit()
    create_one_time_token(db, user, PURPOSE_VERIFY)
    return issue_session(db, user, org.id)


def authenticate(db: Session, email: str, password: str) -> User:
    user = db.scalar(select(User).where(func.lower(User.email) == normalize_email(email)))
    if user is None:
        verify_password(password, _DUMMY_HASH)
        raise AuthError("Invalid email or password.")
    if not verify_password(password, user.password_hash):
        raise AuthError("Invalid email or password.")
    if not user.is_active:
        raise AuthError("This account has been deactivated.")
    if needs_rehash(user.password_hash):
        user.password_hash = hash_password(password)
    return user


def login(db: Session, email: str, password: str, organization_slug: str | None, ip: str | None) -> dict:
    try:
        user = authenticate(db, email, password)
    except AuthError:
        record_audit(db, "user.login_failed", ip_address=ip, details={"email_domain": email.split("@")[-1]})
        db.commit()
        raise
    stmt = (
        select(Membership)
        .join(Organization, Organization.id == Membership.organization_id)
        .where(
            Membership.user_id == user.id,
            Membership.is_active.is_(True),
            Organization.is_active.is_(True),
        )
        .order_by(Membership.created_at)
    )
    if organization_slug:
        stmt = stmt.where(Organization.slug == organization_slug.strip().lower())
    membership = db.scalars(stmt).first()
    if membership is None and not user.is_super_admin:
        raise AuthError("You don't have an active membership in this organization.")
    org_id = membership.organization_id if membership else None
    user.last_login_at = _now()
    record_audit(db, "user.login", organization_id=org_id, user_id=user.id,
                 resource_type="user", resource_id=user.id, ip_address=ip)
    db.commit()
    return issue_session(db, user, org_id)


def _consume_refresh(db: Session, refresh_token: str):
    payload = decode_token(refresh_token, REFRESH)
    record = db.scalar(
        select(AuthToken).where(
            AuthToken.token_hash == hash_token(payload.jti),
            AuthToken.purpose == PURPOSE_REFRESH,
        )
    )
    if record is None or record.user_id != payload.user_id:
        raise AuthError("Refresh token is invalid.")
    if record.used_at is not None:
        # Reuse of a rotated token suggests theft: revoke all of the user's sessions.
        revoke_refresh_tokens(db, payload.user_id)
        db.commit()
        raise AuthError("Refresh token has already been used.")
    if record.expires_at < _now():
        raise AuthError("Refresh token has expired.")
    record.used_at = _now()
    return payload


def refresh_session(db: Session, refresh_token: str) -> dict:
    payload = _consume_refresh(db, refresh_token)
    user = db.get(User, payload.user_id)
    if user is None or not user.is_active:
        raise AuthError("User account is inactive.")
    return issue_session(db, user, payload.organization_id)


def switch_organization(db: Session, user: User, organization_id: uuid.UUID, refresh_token: str) -> dict:
    payload = _consume_refresh(db, refresh_token)
    if payload.user_id != user.id:
        raise AuthError("Refresh token does not belong to the current user.")
    return issue_session(db, user, organization_id)  # validates membership


def logout(db: Session, refresh_token: str) -> None:
    try:
        payload = decode_token(refresh_token, REFRESH)
    except AuthError:
        return
    db.execute(
        update(AuthToken)
        .where(AuthToken.token_hash == hash_token(payload.jti), AuthToken.used_at.is_(None))
        .values(used_at=_now())
    )
    db.commit()


def revoke_refresh_tokens(db: Session, user_id: uuid.UUID) -> None:
    db.execute(
        update(AuthToken)
        .where(AuthToken.user_id == user_id, AuthToken.purpose == PURPOSE_REFRESH, AuthToken.used_at.is_(None))
        .values(used_at=_now())
    )


# --- One-time tokens (password reset / email verification) -------------------

def create_one_time_token(db: Session, user: User, purpose: str) -> str:
    s = get_settings()
    ttl = timedelta(minutes=s.password_reset_expire_minutes) if purpose == PURPOSE_RESET else timedelta(days=2)
    token = generate_opaque_token()
    db.add(AuthToken(user_id=user.id, purpose=purpose, token_hash=hash_token(token), expires_at=_now() + ttl))
    db.commit()
    subject = "Reset your KnowSphere password" if purpose == PURPOSE_RESET else "Verify your KnowSphere email"
    get_email_sender().send(user.email, subject, f"Your one-time code: {token}")
    return token


def _consume_one_time(db: Session, token: str, purpose: str) -> AuthToken:
    record = db.scalar(
        select(AuthToken).where(AuthToken.token_hash == hash_token(token), AuthToken.purpose == purpose)
    )
    if record is None or record.used_at is not None or record.expires_at < _now():
        raise ValidationFailedError("This link is invalid or has expired.")
    record.used_at = _now()
    return record


def request_password_reset(db: Session, email: str) -> str | None:
    user = db.scalar(select(User).where(func.lower(User.email) == normalize_email(email)))
    if user is None or not user.is_active:
        return None  # do not reveal whether the account exists
    return create_one_time_token(db, user, PURPOSE_RESET)


def confirm_password_reset(db: Session, token: str, new_password: str, ip: str | None) -> None:
    record = _consume_one_time(db, token, PURPOSE_RESET)
    user = db.get(User, record.user_id)
    user.password_hash = hash_password(new_password)
    revoke_refresh_tokens(db, user.id)
    record_audit(db, "user.password_reset", user_id=user.id, resource_type="user",
                 resource_id=user.id, ip_address=ip)
    db.commit()


def change_password(db: Session, user: User, current: str, new: str, ip: str | None) -> None:
    if not verify_password(current, user.password_hash):
        raise ValidationFailedError("Current password is incorrect.")
    user.password_hash = hash_password(new)
    revoke_refresh_tokens(db, user.id)
    record_audit(db, "user.password_changed", user_id=user.id, resource_type="user",
                 resource_id=user.id, ip_address=ip)
    db.commit()


def verify_email(db: Session, token: str) -> None:
    record = _consume_one_time(db, token, PURPOSE_VERIFY)
    user = db.get(User, record.user_id)
    user.email_verified_at = _now()
    db.commit()


# --- Invitations ------------------------------------------------------------

def find_invitation(db: Session, token: str) -> Invitation:
    inv = db.scalar(select(Invitation).where(Invitation.token_hash == hash_token(token)))
    if inv is None or inv.accepted_at or inv.revoked_at or inv.expires_at < _now():
        raise ValidationFailedError("This invitation is invalid or has expired.")
    return inv


def accept_invitation(db: Session, token: str, full_name: str, password: str, ip: str | None) -> dict:
    inv = find_invitation(db, token)
    org = db.get(Organization, inv.organization_id)
    if org is None or not org.is_active:
        raise ValidationFailedError("This organization is no longer active.")
    user = db.scalar(select(User).where(func.lower(User.email) == inv.email.lower()))
    if user is None:
        user = User(email=inv.email.lower(), full_name=full_name.strip(),
                    password_hash=hash_password(password), email_verified_at=_now())
        db.add(user)
        db.flush()
    elif not verify_password(password, user.password_hash):
        raise AuthError("An account with this email exists; enter its current password to join.")
    existing = db.scalar(
        select(Membership).where(Membership.user_id == user.id, Membership.organization_id == org.id)
    )
    if existing:
        existing.is_active = True
        existing.role_id = inv.role_id
    else:
        db.add(Membership(user_id=user.id, organization_id=org.id, role_id=inv.role_id,
                          department=inv.department))
    inv.accepted_at = _now()
    record_audit(db, "invitation.accepted", organization_id=org.id, user_id=user.id,
                 resource_type="invitation", resource_id=inv.id, ip_address=ip)
    db.commit()
    return issue_session(db, user, org.id)


def role_permissions(role: str) -> list[str]:
    return sorted(p.value for p in permissions_for(role))
