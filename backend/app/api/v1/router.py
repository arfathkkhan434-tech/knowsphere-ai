from fastapi import APIRouter

from app.api.v1 import (
    admin,
    analytics,
    audit_logs,
    auth,
    chat,
    collections,
    documents,
    invitations,
    organizations,
    search,
    system,
    users,
)

api_router = APIRouter()
for module in (auth, organizations, users, invitations, documents, collections, chat, search,
               analytics, audit_logs, admin, system):
    api_router.include_router(module.router)
