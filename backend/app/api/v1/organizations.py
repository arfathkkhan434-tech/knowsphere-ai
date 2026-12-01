"""Current organization profile, settings and role catalogue."""
from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.database import get_db
from app.models import Role
from app.schemas.organization import (
    OrganizationOut,
    OrganizationSettings,
    OrganizationUpdate,
    RoleOut,
)
from app.security.deps import AuthContext, require_org_context, require_permission
from app.security.permissions import Perm
from app.services.audit import record_audit

router = APIRouter(prefix="/organizations", tags=["organizations"])


def effective_settings(org_settings: dict) -> OrganizationSettings:
    s = get_settings()
    defaults = {
        "chunk_size": s.chunk_size,
        "chunk_overlap": s.chunk_overlap,
        "retrieval_top_k": s.retrieval_top_k,
        "retrieval_min_score": s.retrieval_min_score,
    }
    return OrganizationSettings(**{**defaults, **(org_settings or {})})


@router.get("/current", response_model=OrganizationOut)
def get_current(ctx: AuthContext = Depends(require_org_context)):
    org = ctx.organization
    out = OrganizationOut.model_validate(org)
    out.settings = effective_settings(org.settings).model_dump()
    return out


@router.patch("/current", response_model=OrganizationOut)
def update_current(
    req: OrganizationUpdate,
    ctx: AuthContext = Depends(require_permission(Perm.org_manage)),
    db: Session = Depends(get_db),
):
    org = ctx.organization
    changes = req.model_dump(exclude_unset=True)
    for key, value in changes.items():
        setattr(org, key, value)
    record_audit(db, "organization.updated", ctx=ctx, resource_type="organization",
                 resource_id=org.id, details={"fields": sorted(changes)})
    db.commit()
    return get_current(ctx)


@router.get("/current/settings", response_model=OrganizationSettings)
def get_org_settings(ctx: AuthContext = Depends(require_org_context)):
    return effective_settings(ctx.organization.settings)


@router.put("/current/settings", response_model=OrganizationSettings)
def update_org_settings(
    req: OrganizationSettings,
    ctx: AuthContext = Depends(require_permission(Perm.org_manage)),
    db: Session = Depends(get_db),
):
    org = ctx.organization
    before = effective_settings(org.settings).model_dump()
    org.settings = req.model_dump()
    changed = {k: {"from": before.get(k), "to": v} for k, v in org.settings.items() if before.get(k) != v}
    record_audit(db, "organization.settings_changed", ctx=ctx, resource_type="organization",
                 resource_id=org.id, details={"changes": changed})
    db.commit()
    return req


@router.get("/roles", response_model=list[RoleOut])
def list_roles(_: AuthContext = Depends(require_org_context), db: Session = Depends(get_db)):
    return db.scalars(select(Role).order_by(Role.id)).all()
