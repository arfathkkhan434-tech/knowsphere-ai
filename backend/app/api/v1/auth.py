from __future__ import annotations

from fastapi import APIRouter, Depends, Request, status
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.database import get_db
from app.core.errors import PermissionDeniedError
from app.schemas.auth import (
    ChangePasswordRequest,
    LoginRequest,
    MeResponse,
    PasswordResetConfirm,
    PasswordResetRequest,
    RefreshRequest,
    RegisterRequest,
    SessionResponse,
    SwitchOrganizationRequest,
    TokenIssuedResponse,
    UpdateProfileRequest,
    UserOut,
    VerifyEmailRequest,
)
from app.schemas.common import MessageResponse
from app.security.deps import AuthContext, client_ip, get_auth_context
from app.services import auth as auth_service

router = APIRouter(prefix="/auth", tags=["auth"])


@router.post("/register", response_model=SessionResponse, status_code=status.HTTP_201_CREATED)
def register(req: RegisterRequest, request: Request, db: Session = Depends(get_db)):
    """Create a new organization with the caller as its Company Admin."""
    if not get_settings().allow_public_registration:
        raise PermissionDeniedError(
            "Public sign-up is disabled on this deployment. Ask an administrator for an invitation."
        )
    return auth_service.register(db, req, client_ip(request))


@router.post("/login", response_model=SessionResponse)
def login(req: LoginRequest, request: Request, db: Session = Depends(get_db)):
    return auth_service.login(db, req.email, req.password, req.organization_slug, client_ip(request))


@router.post("/refresh", response_model=SessionResponse)
def refresh(req: RefreshRequest, db: Session = Depends(get_db)):
    return auth_service.refresh_session(db, req.refresh_token)


@router.post("/logout", response_model=MessageResponse)
def logout(req: RefreshRequest, db: Session = Depends(get_db)):
    auth_service.logout(db, req.refresh_token)
    return {"message": "Logged out."}


@router.post("/switch-organization", response_model=SessionResponse)
def switch_organization(
    req: SwitchOrganizationRequest,
    ctx: AuthContext = Depends(get_auth_context),
    db: Session = Depends(get_db),
):
    return auth_service.switch_organization(db, ctx.user, req.organization_id, req.refresh_token)


@router.get("/me", response_model=MeResponse)
def me(ctx: AuthContext = Depends(get_auth_context), db: Session = Depends(get_db)):
    org = ctx.organization
    return {
        "user": ctx.user,
        "organization": {"id": org.id, "name": org.name, "slug": org.slug} if org else None,
        "role": ctx.role,
        "permissions": sorted(p.value for p in ctx.permissions),
        "memberships": auth_service.memberships_for(db, ctx.user),
    }


@router.patch("/me", response_model=UserOut)
def update_profile(
    req: UpdateProfileRequest,
    ctx: AuthContext = Depends(get_auth_context),
    db: Session = Depends(get_db),
):
    ctx.user.full_name = req.full_name.strip()
    db.commit()
    return ctx.user


@router.post("/change-password", response_model=MessageResponse)
def change_password(
    req: ChangePasswordRequest,
    ctx: AuthContext = Depends(get_auth_context),
    db: Session = Depends(get_db),
):
    auth_service.change_password(db, ctx.user, req.current_password, req.new_password, ctx.ip_address)
    return {"message": "Password changed. Other sessions have been signed out."}


def _dev_token(token: str | None) -> str | None:
    return token if get_settings().environment in ("development", "test") else None


@router.post("/password-reset/request", response_model=TokenIssuedResponse)
def password_reset_request(req: PasswordResetRequest, db: Session = Depends(get_db)):
    token = auth_service.request_password_reset(db, req.email)
    return {
        "message": "If an account exists for that email, a reset link has been sent.",
        "dev_token": _dev_token(token),
    }


@router.post("/password-reset/confirm", response_model=MessageResponse)
def password_reset_confirm(req: PasswordResetConfirm, request: Request, db: Session = Depends(get_db)):
    auth_service.confirm_password_reset(db, req.token, req.new_password, client_ip(request))
    return {"message": "Password has been reset. Please sign in."}


@router.post("/verify-email/request", response_model=TokenIssuedResponse)
def verify_email_request(ctx: AuthContext = Depends(get_auth_context), db: Session = Depends(get_db)):
    if ctx.user.email_verified_at:
        return {"message": "Email is already verified."}
    token = auth_service.create_one_time_token(db, ctx.user, auth_service.PURPOSE_VERIFY)
    return {"message": "Verification email sent.", "dev_token": _dev_token(token)}


@router.post("/verify-email/confirm", response_model=MessageResponse)
def verify_email_confirm(req: VerifyEmailRequest, db: Session = Depends(get_db)):
    auth_service.verify_email(db, req.token)
    return {"message": "Email verified."}
