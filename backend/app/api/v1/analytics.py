"""Analytics computed from real database records."""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

from fastapi import APIRouter, Depends, Query
from sqlalchemy import Date, cast, distinct, func, select
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.models import (
    AuditLog,
    Citation,
    Conversation,
    Document,
    DocumentChunk,
    DocumentStatus,
    Membership,
    Message,
    UsageRecord,
    User,
)
from app.repositories.documents import accessible_documents_filter
from app.security.deps import AuthContext, require_permission
from app.security.permissions import Perm

router = APIRouter(prefix="/analytics", tags=["analytics"])


def _since(days: int) -> datetime:
    return datetime.now(timezone.utc) - timedelta(days=days)


def _fill_days(rows: dict[date, float], days: int) -> list[dict]:
    today = datetime.now(timezone.utc).date()
    return [
        {"date": (d := today - timedelta(days=i)).isoformat(), "value": rows.get(d, 0)}
        for i in range(days - 1, -1, -1)
    ]


@router.get("/overview")
def overview(
    ctx: AuthContext = Depends(require_permission(Perm.documents_read)),
    db: Session = Depends(get_db),
):
    """Dashboard summary. Org-wide figures require analytics.view; other members
    see their own activity and the documents they can access."""
    org_wide = ctx.has(Perm.analytics_view)
    doc_filter = accessible_documents_filter(ctx)
    status_counts = dict(
        db.execute(select(Document.status, func.count()).where(doc_filter).group_by(Document.status)).all()
    )
    chunks = db.scalar(
        select(func.count()).select_from(DocumentChunk)
        .join(Document, Document.id == DocumentChunk.document_id).where(doc_filter)
    )
    q_scope = [Conversation.organization_id == ctx.org_id, Message.role == "user"]
    u_scope = [UsageRecord.organization_id == ctx.org_id]
    if not org_wide:
        q_scope.append(Conversation.user_id == ctx.user.id)
        u_scope.append(UsageRecord.user_id == ctx.user.id)
    questions = db.scalar(
        select(func.count()).select_from(Message)
        .join(Conversation, Conversation.id == Message.conversation_id).where(*q_scope)
    )
    usage = db.execute(
        select(func.coalesce(func.sum(UsageRecord.total_tokens), 0),
               func.count().filter(UsageRecord.kind == "chat"),
               func.count().filter(UsageRecord.kind == "search"))
        .where(*u_scope)
    ).one()
    members = None
    if org_wide:
        members = db.scalar(
            select(func.count()).select_from(Membership)
            .where(Membership.organization_id == ctx.org_id, Membership.is_active.is_(True))
        )
    recent_docs = db.scalars(
        select(Document).where(doc_filter).order_by(Document.created_at.desc()).limit(6)
    ).all()
    recent_convs = db.scalars(
        select(Conversation)
        .where(Conversation.organization_id == ctx.org_id, Conversation.user_id == ctx.user.id)
        .order_by(Conversation.updated_at.desc()).limit(6)
    ).all()
    return {
        "scope": "organization" if org_wide else "personal",
        "documents": {
            "total": sum(status_counts.values()),
            "by_status": {s.value: status_counts.get(s, 0) for s in DocumentStatus},
        },
        "chunks": chunks,
        "members": members,
        "questions": questions,
        "tokens": int(usage[0]),
        "chat_requests": usage[1],
        "search_requests": usage[2],
        "recent_documents": [
            {"id": str(d.id), "title": d.title, "status": d.status.value, "file_extension": d.file_extension,
             "chunk_count": d.chunk_count, "created_at": d.created_at.isoformat()}
            for d in recent_docs
        ],
        "recent_conversations": [
            {"id": str(c.id), "title": c.title, "updated_at": c.updated_at.isoformat()} for c in recent_convs
        ],
    }


@router.get("/activity")
def activity(
    days: int = Query(default=30, ge=1, le=365),
    ctx: AuthContext = Depends(require_permission(Perm.analytics_view)),
    db: Session = Depends(get_db),
):
    since = _since(days)
    day = cast(Message.created_at, Date)
    questions = dict(db.execute(
        select(day, func.count()).join(Conversation, Conversation.id == Message.conversation_id)
        .where(Conversation.organization_id == ctx.org_id, Message.role == "user", Message.created_at >= since)
        .group_by(day)
    ).all())
    active = dict(db.execute(
        select(day, func.count(distinct(Conversation.user_id)))
        .join(Conversation, Conversation.id == Message.conversation_id)
        .where(Conversation.organization_id == ctx.org_id, Message.role == "user", Message.created_at >= since)
        .group_by(day)
    ).all())
    dday = cast(Document.created_at, Date)
    uploads = dict(db.execute(
        select(dday, func.count()).where(Document.organization_id == ctx.org_id, Document.created_at >= since)
        .group_by(dday)
    ).all())
    uday = cast(UsageRecord.created_at, Date)
    tokens = dict(db.execute(
        select(uday, func.sum(UsageRecord.total_tokens))
        .where(UsageRecord.organization_id == ctx.org_id, UsageRecord.created_at >= since)
        .group_by(uday)
    ).all())
    return {
        "days": days,
        "questions": _fill_days(questions, days),
        "active_users": _fill_days(active, days),
        "uploads": _fill_days(uploads, days),
        "tokens": _fill_days({k: int(v or 0) for k, v in tokens.items()}, days),
    }


@router.get("/documents")
def document_analytics(
    limit: int = Query(default=10, ge=1, le=50),
    ctx: AuthContext = Depends(require_permission(Perm.analytics_view)),
    db: Session = Depends(get_db),
):
    top = db.execute(
        select(Document.id, Document.title, func.count(Citation.id).label("citations"))
        .join(Citation, Citation.document_id == Document.id)
        .where(accessible_documents_filter(ctx))
        .group_by(Document.id, Document.title)
        .order_by(func.count(Citation.id).desc())
        .limit(limit)
    ).all()
    failed = db.scalars(
        select(Document).where(accessible_documents_filter(ctx), Document.status == DocumentStatus.failed)
        .order_by(Document.updated_at.desc()).limit(50)
    ).all()
    by_type = db.execute(
        select(Document.file_extension, func.count())
        .where(accessible_documents_filter(ctx)).group_by(Document.file_extension)
    ).all()
    by_category = db.execute(
        select(func.coalesce(Document.category, "Uncategorized"), func.count())
        .where(accessible_documents_filter(ctx)).group_by(Document.category)
    ).all()
    return {
        "most_cited": [{"document_id": str(i), "title": t, "citations": c} for i, t, c in top],
        "failed": [{"id": str(d.id), "title": d.title, "error": d.error_message,
                    "updated_at": d.updated_at.isoformat()} for d in failed],
        "by_type": {ext: n for ext, n in by_type},
        "by_category": {cat: n for cat, n in by_category},
    }


@router.get("/retrieval")
def retrieval_analytics(
    days: int = Query(default=30, ge=1, le=365),
    ctx: AuthContext = Depends(require_permission(Perm.analytics_view)),
    db: Session = Depends(get_db),
):
    since = _since(days)
    stats = db.execute(
        select(
            func.count(),
            func.avg(UsageRecord.top_score),
            func.avg(UsageRecord.retrieved_chunks),
            func.count().filter(UsageRecord.retrieved_chunks == 0),
        ).where(UsageRecord.organization_id == ctx.org_id, UsageRecord.kind == "chat",
                UsageRecord.created_at >= since)
    ).one()
    msg = db.execute(
        select(
            func.count().filter(Message.grounded.is_(True)),
            func.count().filter(Message.grounded.is_(False)),
            func.avg(Message.latency_ms),
            func.count().filter(Message.feedback == 1),
            func.count().filter(Message.feedback == -1),
        )
        .join(Conversation, Conversation.id == Message.conversation_id)
        .where(Conversation.organization_id == ctx.org_id, Message.role == "assistant",
               Message.created_at >= since)
    ).one()
    total = msg[0] + msg[1]
    return {
        "queries": stats[0],
        "avg_top_score": round(float(stats[1]), 4) if stats[1] is not None else None,
        "avg_chunks_retrieved": round(float(stats[2]), 2) if stats[2] is not None else None,
        "no_result_queries": stats[3],
        "grounded_answers": msg[0],
        "unanswered": msg[1],
        "grounded_rate": round(msg[0] / total, 4) if total else None,
        "avg_latency_ms": int(msg[2]) if msg[2] is not None else None,
        "feedback_positive": msg[3],
        "feedback_negative": msg[4],
    }


@router.get("/usage")
def usage_analytics(
    days: int = Query(default=30, ge=1, le=365),
    ctx: AuthContext = Depends(require_permission(Perm.usage_view)),
    db: Session = Depends(get_db),
):
    since = _since(days)
    scope = (UsageRecord.organization_id == ctx.org_id, UsageRecord.created_at >= since)
    by_kind = db.execute(
        select(UsageRecord.kind, func.count(), func.sum(UsageRecord.prompt_tokens),
               func.sum(UsageRecord.completion_tokens))
        .where(*scope).group_by(UsageRecord.kind)
    ).all()
    by_model = db.execute(
        select(func.coalesce(UsageRecord.provider, "none"), func.coalesce(UsageRecord.model, "-"),
               func.count(), func.sum(UsageRecord.total_tokens))
        .where(*scope).group_by(UsageRecord.provider, UsageRecord.model)
        .order_by(func.sum(UsageRecord.total_tokens).desc())
    ).all()
    by_user = db.execute(
        select(User.full_name, func.count(), func.sum(UsageRecord.total_tokens))
        .join(User, User.id == UsageRecord.user_id)
        .where(*scope, UsageRecord.kind == "chat")
        .group_by(User.full_name).order_by(func.count().desc()).limit(10)
    ).all()
    return {
        "days": days,
        "by_kind": [{"kind": k, "requests": n, "prompt_tokens": int(p or 0), "completion_tokens": int(c or 0)}
                    for k, n, p, c in by_kind],
        "by_model": [{"provider": p, "model": m, "requests": n, "tokens": int(t or 0)}
                     for p, m, n, t in by_model],
        "top_users": [{"name": u, "questions": n, "tokens": int(t or 0)} for u, n, t in by_user],
    }


@router.get("/login-activity")
def login_activity(
    days: int = Query(default=30, ge=1, le=365),
    ctx: AuthContext = Depends(require_permission(Perm.analytics_view)),
    db: Session = Depends(get_db),
):
    day = cast(AuditLog.created_at, Date)
    rows = dict(db.execute(
        select(day, func.count(distinct(AuditLog.user_id)))
        .where(AuditLog.organization_id == ctx.org_id, AuditLog.action == "user.login",
               AuditLog.created_at >= _since(days))
        .group_by(day)
    ).all())
    return {"days": days, "logins": _fill_days(rows, days)}
