"""Role-based permission model (single source of truth)."""
from __future__ import annotations

from enum import StrEnum


class RoleName(StrEnum):
    company_admin = "company_admin"
    hr_manager = "hr_manager"
    employee = "employee"


class Perm(StrEnum):
    documents_read = "documents.read"
    documents_upload = "documents.upload"
    documents_manage = "documents.manage"
    collections_manage = "collections.manage"
    chat_use = "chat.use"
    search_use = "search.use"
    members_read = "members.read"
    members_manage = "members.manage"
    analytics_view = "analytics.view"
    usage_view = "usage.view"
    audit_view = "audit.view"
    org_manage = "org.manage"


ROLE_PERMISSIONS: dict[RoleName, frozenset[Perm]] = {
    RoleName.company_admin: frozenset(Perm),
    RoleName.hr_manager: frozenset(
        {
            Perm.documents_read,
            Perm.documents_upload,
            Perm.documents_manage,
            Perm.collections_manage,
            Perm.chat_use,
            Perm.search_use,
            Perm.members_read,
            Perm.analytics_view,
            Perm.usage_view,
        }
    ),
    RoleName.employee: frozenset({Perm.documents_read, Perm.chat_use, Perm.search_use}),
}

ROLE_INFO: dict[RoleName, tuple[str, str]] = {
    RoleName.company_admin: (
        "Company Admin",
        "Manages the organization, members, documents, settings and analytics.",
    ),
    RoleName.hr_manager: (
        "HR Manager",
        "Uploads and organizes HR documents and policies, views analytics.",
    ),
    RoleName.employee: (
        "Employee",
        "Asks questions and searches the documents they are authorized to see.",
    ),
}

# Roles allowed to see every document in their organization regardless of
# document-level restrictions.
UNRESTRICTED_ROLES = frozenset({RoleName.company_admin})


def permissions_for(role: str) -> frozenset[Perm]:
    try:
        return ROLE_PERMISSIONS[RoleName(role)]
    except ValueError:
        return frozenset()
