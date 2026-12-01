from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import BaseModel, EmailStr, Field, field_validator

from app.schemas.common import ORMModel, validate_password_strength
from app.security.permissions import RoleName


class OrganizationSettings(BaseModel):
    chunk_size: int = Field(default=500, ge=200, le=4000)
    chunk_overlap: int = Field(default=80, ge=0, le=1000)
    retrieval_top_k: int = Field(default=6, ge=1, le=20)
    retrieval_min_score: float = Field(default=0.24, ge=0.0, le=1.0)
    allow_employee_uploads: bool = False

    @field_validator("chunk_overlap")
    @classmethod
    def _overlap(cls, v, info):
        size = info.data.get("chunk_size", 500)
        if v >= size // 2:
            raise ValueError("chunk_overlap must be less than half of chunk_size")
        return v


class OrganizationOut(ORMModel):
    id: uuid.UUID
    name: str
    slug: str
    description: str | None
    industry: str | None
    settings: dict
    is_active: bool
    created_at: datetime


class OrganizationUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=200)
    description: str | None = Field(default=None, max_length=2000)
    industry: str | None = Field(default=None, max_length=120)


class MemberOut(BaseModel):
    membership_id: uuid.UUID
    user_id: uuid.UUID
    email: str
    full_name: str
    role: str
    department: str | None
    job_title: str | None
    is_active: bool
    joined_at: datetime
    last_login_at: datetime | None


class MemberUpdate(BaseModel):
    role: RoleName | None = None
    department: str | None = Field(default=None, max_length=120)
    job_title: str | None = Field(default=None, max_length=120)
    is_active: bool | None = None


class InvitationCreate(BaseModel):
    email: EmailStr
    role: RoleName = RoleName.employee
    department: str | None = Field(default=None, max_length=120)


class InvitationOut(ORMModel):
    id: uuid.UUID
    email: str
    role: str
    department: str | None
    expires_at: datetime
    accepted_at: datetime | None
    revoked_at: datetime | None
    created_at: datetime
    status: str


class InvitationCreated(InvitationOut):
    # The raw token is returned once so an admin can share the link when no
    # email service is configured.
    token: str


class InvitationPreview(BaseModel):
    organization_name: str
    email: str
    role: str
    expires_at: datetime


class AcceptInvitationRequest(BaseModel):
    token: str
    full_name: str = Field(min_length=2, max_length=200)
    password: str

    _pw = field_validator("password")(validate_password_strength)


class RoleOut(ORMModel):
    name: str
    display_name: str
    description: str | None
    permissions: list[str]
