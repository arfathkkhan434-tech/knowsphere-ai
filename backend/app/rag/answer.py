"""Grounded question answering (the RAG pipeline).

question -> (auth context already resolved) -> embed -> permission-filtered
vector search -> threshold -> LLM with delimited context -> citation mapping
-> persistence (messages, citations, usage, audit).

`run_answer` is a generator of events so the same code path serves both the
streaming and the non-streaming chat endpoints.
"""
from __future__ import annotations

import re
import time
from collections.abc import Iterator

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.models import Citation, Conversation, Message
from app.models.base import utcnow
from app.rag.llm import LLMError, LLMNotConfigured, LLMResult, get_llm_provider
from app.rag.prompts import (
    INSUFFICIENT_INFO_MESSAGE,
    build_messages,
    extractive_answer,
)
from app.rag.retrieval import RetrievedChunk, retrieve
from app.security.deps import AuthContext
from app.services.audit import record_audit, record_usage

_CITE = re.compile(r"\[(\d{1,2})\]")
HISTORY_MESSAGES = 6
FOLLOW_UP_MAX_WORDS = 12
_FOLLOW_UP_CUE = re.compile(
    r"\b(it|its|that|this|those|these|they|them|their|there|same|also|else|more|"
    r"what about|how about|and what|instead|then)\b",
    re.I,
)


def retrieval_settings(ctx: AuthContext) -> tuple[int, float]:
    s = get_settings()
    org_settings = (ctx.organization.settings or {}) if ctx.organization else {}
    top_k = int(org_settings.get("retrieval_top_k", s.retrieval_top_k))
    min_score = float(org_settings.get("retrieval_min_score", s.retrieval_min_score))
    return max(1, min(top_k, 20)), min_score


def _history(db: Session, conversation: Conversation, exclude_id) -> list[tuple[str, str]]:
    rows = db.scalars(
        select(Message)
        .where(Message.conversation_id == conversation.id, Message.id != exclude_id)
        .order_by(Message.created_at.desc())
        .limit(HISTORY_MESSAGES)
    ).all()
    return [(m.role, m.content[:2000]) for m in reversed(rows)]


def _retrieval_query(question: str, history: list[tuple[str, str]]) -> str:
    """Short follow-ups that refer back ("what about part-time staff?", "does it
    apply to contractors?") are expanded with the previous user question so
    retrieval keeps the topic. Self-contained questions are used as-is."""
    if len(question.split()) <= FOLLOW_UP_MAX_WORDS and _FOLLOW_UP_CUE.search(question):
        previous = [c for r, c in history if r == "user"]
        if previous:
            return f"{previous[-1]} {question}"
    return question


def is_insufficient(text: str) -> bool:
    normalized = text.strip().strip('"').lower()
    return normalized.startswith(INSUFFICIENT_INFO_MESSAGE[:45].lower())


def select_citations(text: str, chunks: list[RetrievedChunk]) -> list[tuple[int, RetrievedChunk]]:
    """Map [n] markers to retrieved chunks. Markers outside the retrieved range are
    ignored, so a citation can never point to something that wasn't retrieved."""
    referenced = sorted({int(n) for n in _CITE.findall(text) if 1 <= int(n) <= len(chunks)})
    if not referenced:
        referenced = list(range(1, len(chunks) + 1))
    return [(n, chunks[n - 1]) for n in referenced]


def serialize_message(message: Message) -> dict:
    return {
        "id": str(message.id),
        "conversation_id": str(message.conversation_id),
        "role": message.role,
        "content": message.content,
        "grounded": message.grounded,
        "feedback": message.feedback,
        "provider": message.provider,
        "model": message.model,
        "prompt_tokens": message.prompt_tokens,
        "completion_tokens": message.completion_tokens,
        "latency_ms": message.latency_ms,
        "created_at": message.created_at.isoformat(),
        "citations": [
            {
                "rank": c.rank,
                "document_id": str(c.document_id) if c.document_id else None,
                "chunk_id": str(c.chunk_id) if c.chunk_id else None,
                "document_title": c.document_title,
                "page_number": c.page_number,
                "score": c.score,
                "snippet": c.snippet,
            }
            for c in message.citations
        ],
    }


def run_answer(
    db: Session, ctx: AuthContext, conversation: Conversation, question: str, *, stream: bool
) -> Iterator[dict]:
    started = time.perf_counter()
    s = get_settings()

    user_msg = Message(conversation_id=conversation.id, role="user", content=question)
    db.add(user_msg)
    if conversation.title == "New conversation":
        conversation.title = (question[:80] + "…") if len(question) > 80 else question
    conversation.updated_at = utcnow()
    db.commit()

    history = _history(db, conversation, user_msg.id)
    top_k, min_score = retrieval_settings(ctx)
    chunks = retrieve(db, ctx, _retrieval_query(question, history), top_k=top_k, min_score=min_score)
    yield {"type": "status", "retrieved": len(chunks)}

    provider_name, model_name = "none", None
    result = LLMResult(text="", model="")
    grounded = bool(chunks)

    if not chunks:
        result.text = INSUFFICIENT_INFO_MESSAGE
        yield {"type": "delta", "text": result.text}
    else:
        try:
            provider = get_llm_provider(s)
            provider_name, model_name = provider.name, provider.model
            messages = build_messages(question, chunks, history)
            if stream:
                for delta in provider.stream(messages):
                    if delta.final is not None:
                        result = delta.final
                    elif delta.text:
                        yield {"type": "delta", "text": delta.text}
            else:
                result = provider.generate(messages)
                yield {"type": "delta", "text": result.text}
        except LLMNotConfigured as exc:
            result = LLMResult(text=extractive_answer(chunks, f"_{exc}_"), model="")
            provider_name, model_name = "none", None
            yield {"type": "reset"}
            yield {"type": "delta", "text": result.text}
        except LLMError as exc:
            notice = f"_AI generation is unavailable ({exc}). Showing the most relevant passages instead._"
            result = LLMResult(text=extractive_answer(chunks, notice), model="")
            provider_name, model_name = "none", None
            yield {"type": "reset"}
            yield {"type": "delta", "text": result.text}

        if not result.text.strip() or is_insufficient(result.text):
            result.text = INSUFFICIENT_INFO_MESSAGE
            grounded = False
        elif result.truncated:
            notice = ("\n\n_The answer was cut short because it reached the configured length "
                      "limit (LLM_MAX_TOKENS)._")
            result.text += notice
            yield {"type": "delta", "text": notice}

    assistant = Message(
        conversation_id=conversation.id,
        role="assistant",
        content=result.text,
        grounded=grounded,
        provider=provider_name,
        model=model_name or result.model or None,
        prompt_tokens=result.prompt_tokens,
        completion_tokens=result.completion_tokens,
        latency_ms=int((time.perf_counter() - started) * 1000),
    )
    db.add(assistant)
    db.flush()
    if grounded:
        for n, chunk in select_citations(result.text, chunks):
            db.add(
                Citation(
                    message_id=assistant.id,
                    document_id=chunk.document_id,
                    chunk_id=chunk.chunk_id,
                    rank=n,
                    document_title=chunk.document_title,
                    page_number=chunk.page_number,
                    score=chunk.score,
                    snippet=chunk.content[:1500],
                )
            )
    record_usage(
        db,
        organization_id=ctx.org_id,
        user_id=ctx.user.id,
        kind="chat",
        provider=provider_name,
        model=assistant.model,
        prompt_tokens=result.prompt_tokens,
        completion_tokens=result.completion_tokens,
        retrieved_chunks=len(chunks),
        top_score=chunks[0].score if chunks else None,
    )
    record_audit(
        db,
        "ai.query",
        ctx=ctx,
        resource_type="conversation",
        resource_id=conversation.id,
        details={"retrieved": len(chunks), "grounded": grounded, "provider": provider_name},
    )
    db.commit()
    db.refresh(assistant)
    yield {"type": "done", "message": serialize_message(assistant)}


def answer_question(
    db: Session, ctx: AuthContext, conversation: Conversation, question: str
) -> dict:
    final: dict | None = None
    for event in run_answer(db, ctx, conversation, question, stream=False):
        if event["type"] == "done":
            final = event["message"]
    assert final is not None
    return final
