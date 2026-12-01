from __future__ import annotations

import json
import logging
import uuid

from fastapi import APIRouter, Depends, Query, status
from fastapi.responses import StreamingResponse
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.database import SessionLocal, get_db
from app.core.errors import NotFoundError
from app.models import Conversation, Message
from app.rag.answer import answer_question, run_answer, serialize_message
from app.schemas.chat import (
    AskRequest,
    ConversationCreate,
    ConversationOut,
    FeedbackRequest,
    MessageOut,
)
from app.schemas.common import Page
from app.security.deps import AuthContext, build_context, require_permission
from app.security.permissions import Perm

router = APIRouter(prefix="/chat", tags=["chat"])
logger = logging.getLogger(__name__)


def _get_conversation(db: Session, ctx: AuthContext, conversation_id: uuid.UUID) -> Conversation:
    """Conversations are private to their owner within their organization."""
    conv = db.scalar(
        select(Conversation).where(
            Conversation.id == conversation_id,
            Conversation.organization_id == ctx.org_id,
            Conversation.user_id == ctx.user.id,
        )
    )
    if conv is None:
        raise NotFoundError("Conversation not found.")
    return conv


@router.get("/conversations", response_model=Page[ConversationOut])
def list_conversations(
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    ctx: AuthContext = Depends(require_permission(Perm.chat_use)),
    db: Session = Depends(get_db),
):
    base = (Conversation.organization_id == ctx.org_id, Conversation.user_id == ctx.user.id)
    total = db.scalar(select(func.count()).select_from(Conversation).where(*base))
    counts = (
        select(Message.conversation_id, func.count().label("n"))
        .group_by(Message.conversation_id).subquery()
    )
    rows = db.execute(
        select(Conversation, func.coalesce(counts.c.n, 0))
        .outerjoin(counts, counts.c.conversation_id == Conversation.id)
        .where(*base)
        .order_by(Conversation.updated_at.desc())
        .limit(limit).offset(offset)
    ).all()
    items = [
        ConversationOut(id=c.id, title=c.title, created_at=c.created_at, updated_at=c.updated_at, message_count=n)
        for c, n in rows
    ]
    return {"items": items, "total": total}


@router.post("/conversations", response_model=ConversationOut, status_code=status.HTTP_201_CREATED)
def create_conversation(
    req: ConversationCreate,
    ctx: AuthContext = Depends(require_permission(Perm.chat_use)),
    db: Session = Depends(get_db),
):
    conv = Conversation(organization_id=ctx.org_id, user_id=ctx.user.id,
                        title=(req.title or "").strip() or "New conversation")
    db.add(conv)
    db.commit()
    db.refresh(conv)
    return ConversationOut(id=conv.id, title=conv.title, created_at=conv.created_at, updated_at=conv.updated_at)


@router.get("/conversations/{conversation_id}/messages", response_model=list[MessageOut])
def list_messages(
    conversation_id: uuid.UUID,
    ctx: AuthContext = Depends(require_permission(Perm.chat_use)),
    db: Session = Depends(get_db),
):
    conv = _get_conversation(db, ctx, conversation_id)
    msgs = db.scalars(
        select(Message).where(Message.conversation_id == conv.id).order_by(Message.created_at)
    ).all()
    return [serialize_message(m) for m in msgs]


@router.patch("/conversations/{conversation_id}", response_model=ConversationOut)
def rename_conversation(
    conversation_id: uuid.UUID,
    req: ConversationCreate,
    ctx: AuthContext = Depends(require_permission(Perm.chat_use)),
    db: Session = Depends(get_db),
):
    conv = _get_conversation(db, ctx, conversation_id)
    if req.title and req.title.strip():
        conv.title = req.title.strip()
        db.commit()
    return ConversationOut(id=conv.id, title=conv.title, created_at=conv.created_at, updated_at=conv.updated_at)


@router.delete("/conversations/{conversation_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_conversation(
    conversation_id: uuid.UUID,
    ctx: AuthContext = Depends(require_permission(Perm.chat_use)),
    db: Session = Depends(get_db),
):
    db.delete(_get_conversation(db, ctx, conversation_id))
    db.commit()


@router.post(
    "/conversations/{conversation_id}/messages",
    response_model=MessageOut,
    responses={200: {"content": {"application/x-ndjson": {}}}},
)
def ask(
    conversation_id: uuid.UUID,
    req: AskRequest,
    stream: bool = Query(default=False, description="Stream NDJSON events"),
    ctx: AuthContext = Depends(require_permission(Perm.chat_use)),
    db: Session = Depends(get_db),
):
    """Ask a question. With `stream=true` the response is NDJSON events:
    `status`, `delta` (answer text), `reset`, and finally `done` with the stored
    message including citations."""
    conv = _get_conversation(db, ctx, conversation_id)
    question = req.question.strip()
    if not stream:
        return answer_question(db, ctx, conv, question)

    user_id, org_id, ip, conv_id = ctx.user.id, ctx.org_id, ctx.ip_address, conv.id

    def events():
        # The request-scoped session is closed before streaming starts, so the
        # generator uses its own session and re-validates the auth context.
        sdb = SessionLocal()
        try:
            sctx = build_context(sdb, user_id, org_id, ip)
            sconv = sdb.get(Conversation, conv_id)
            for event in run_answer(sdb, sctx, sconv, question, stream=True):
                yield json.dumps(event, default=str) + "\n"
        except Exception:
            logger.exception("Streaming answer failed")
            yield json.dumps({"type": "error", "message": "The answer could not be generated."}) + "\n"
        finally:
            sdb.close()

    return StreamingResponse(events(), media_type="application/x-ndjson")


@router.post("/messages/{message_id}/feedback", response_model=MessageOut)
def message_feedback(
    message_id: uuid.UUID,
    req: FeedbackRequest,
    ctx: AuthContext = Depends(require_permission(Perm.chat_use)),
    db: Session = Depends(get_db),
):
    msg = db.scalar(
        select(Message)
        .join(Conversation, Conversation.id == Message.conversation_id)
        .where(
            Message.id == message_id,
            Message.role == "assistant",
            Conversation.organization_id == ctx.org_id,
            Conversation.user_id == ctx.user.id,
        )
    )
    if msg is None:
        raise NotFoundError("Message not found.")
    msg.feedback = req.value
    msg.feedback_comment = req.comment
    db.commit()
    db.refresh(msg)
    return serialize_message(msg)
