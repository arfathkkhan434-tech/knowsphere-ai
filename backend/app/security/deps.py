"""FastAPI dependencies for authentication and authorization.

Every request re-validates the user, organization and membership from the
database: role/organization claims inside the JWT are never trusted on their own.
"""
from __future__ import annotations

import uuid
from dataclasses import dataclass, field

from fastapi import Depends, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.errors import AuthError, PermissionDeniedError
from app.models import Membership, Organization, User
from app.security.permissions import UNRESTRICTED_ROLES, Perm, permissions_for
from app.security.tokens import ACCESS, decode_token

_bearer = HTTPBearer(auto_error=False)


@dataclass
class AuthContext:
    user: User
    organization: Organization | None = None
    membership: Membership | None = None
    permissions: frozenset[Perm] = field(default_factory=frozenset)
    ip_address: str | None = None

    @property
    def role(self) -> str | None:
        return self.membership.role.name if self.membership else None

    @property
    def org_id(self) -> uuid.UUID:
        if self.organization is None:
            raise PermissionDeniedError("This action requires an organization context.")
        return self.organization.id

    @property
    def has_unrestricted_document_access(self) -> bool:
        return self.role in UNRESTRICTED_ROLES

    def has(self, perm: Perm) -> bool:
        return perm in self.permissions

    def require(self, perm: Perm) -> None:
        if not self.has(perm):
            raise PermissionDeniedError("You do not have permission to perform this action.")


def client_ip(request: Request) -> str | None:
    forwarded = request.headers.get("x-forwarded-for")
    if forwarded:
        return forwarded.split(",")[0].strip()
    return request.client.host if request.client else None


def build_context(
    db: Session, user_id: uuid.UUID, org_id: uuid.UUID | None, ip: str | None = None
) -> AuthContext:
    user = db.get(User, user_id)
    if user is None or not user.is_active:
        raise AuthError("User account is inactive or does not exist.")
    ctx = AuthContext(user=user, ip_address=ip)
    if org_id is not None:
        membership = db.scalar(
            select(Membership).where(
                Membership.user_id == user.id,
                Membership.organization_id == org_id,
                Membership.is_active.is_(True),
            )
        )
        org = db.get(Organization, org_id)
        if membership is None or org is None or not org.is_active:
            raise AuthError("Your organization membership is no longer active.")
        ctx.organization, ctx.membership = org, membership
        ctx.permissions = permissions_for(membership.role.name)
    return ctx


def get_auth_context(
    request: Request,
    credentials: HTTPAuthorizationCredentials | None = Depends(_bearer),
    db: Session = Depends(get_db),
) -> AuthContext:
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise AuthError("Not authenticated.")
    payload = decode_token(credentials.credentials, ACCESS)
    ctx = build_context(db, payload.user_id, payload.organization_id, client_ip(request))
    request.state.user_id = str(ctx.user.id)
    return ctx


def require_org_context(ctx: AuthContext = Depends(get_auth_context)) -> AuthContext:
    _ = ctx.org_id  # raises if missing
    return ctx


def require_permission(perm: Perm):
    def _dep(ctx: AuthContext = Depends(require_org_context)) -> AuthContext:
        ctx.require(perm)
        return ctx

    return _dep


def require_super_admin(ctx: AuthContext = Depends(get_auth_context)) -> AuthContext:
    if not ctx.user.is_super_admin:
        raise PermissionDeniedError("Super Admin access required.")
    return ctx
