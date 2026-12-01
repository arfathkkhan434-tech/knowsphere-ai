from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import BaseModel, EmailStr, Field, field_validator

from app.schemas.common import ORMModel, validate_password_strength

SLUG_PATTERN = r"^[a-z0-9](?:[a-z0-9-]{1,62}[a-z0-9])$"


class UserOut(ORMModel):
    id: uuid.UUID
    email: EmailStr
    full_name: str
    is_active: bool
    is_super_admin: bool
    email_verified_at: datetime | None = None
    last_login_at: datetime | None = None
    created_at: datetime


class OrganizationBrief(ORMModel):
    id: uuid.UUID
    name: str
    slug: str


class MembershipBrief(BaseModel):
    organization: OrganizationBrief
    role: str


class RegisterRequest(BaseModel):
    full_name: str = Field(min_length=2, max_length=200)
    email: EmailStr
    password: str
    organization_name: str = Field(min_length=2, max_length=200)
    organization_slug: str | None = Field(default=None, pattern=SLUG_PATTERN)
    industry: str | None = Field(default=None, max_length=120)

    _pw = field_validator("password")(validate_password_strength)


class LoginRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=1, max_length=128)
    organization_slug: str | None = None


class RefreshRequest(BaseModel):
    refresh_token: str


class SwitchOrganizationRequest(BaseModel):
    organization_id: uuid.UUID
    refresh_token: str


class SessionResponse(BaseModel):
    access_token: str
    refresh_token: str
    token_type: str = "bearer"
    expires_in: int
    user: UserOut
    organization: OrganizationBrief | None
    role: str | None
    permissions: list[str]
    memberships: list[MembershipBrief]


class MeResponse(BaseModel):
    user: UserOut
    organization: OrganizationBrief | None
    role: str | None
    permissions: list[str]
    memberships: list[MembershipBrief]


class PasswordResetRequest(BaseModel):
    email: EmailStr


class PasswordResetConfirm(BaseModel):
    token: str
    new_password: str

    _pw = field_validator("new_password")(validate_password_strength)


class ChangePasswordRequest(BaseModel):
    current_password: str
    new_password: str

    _pw = field_validator("new_password")(validate_password_strength)


class VerifyEmailRequest(BaseModel):
    token: str


class UpdateProfileRequest(BaseModel):
    full_name: str = Field(min_length=2, max_length=200)


class TokenIssuedResponse(BaseModel):
    message: str
    # Only populated when ENVIRONMENT=development (no email server in dev).
    dev_token: str | None = None
