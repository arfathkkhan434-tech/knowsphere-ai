"""Permission-filtered vector retrieval over pgvector."""
from __future__ import annotations

import uuid
from dataclasses import dataclass

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.models import CollectionDocument, Document, DocumentChunk, DocumentStatus
from app.rag.embeddings import get_embedder
from app.repositories.documents import accessible_documents_filter
from app.security.deps import AuthContext


@dataclass(frozen=True)
class RetrievedChunk:
    chunk_id: uuid.UUID
    document_id: uuid.UUID
    document_title: str
    page_number: int | None
    content: str
    score: float  # cosine similarity in [-1, 1]


def retrieve(
    db: Session,
    ctx: AuthContext,
    query: str,
    *,
    top_k: int,
    min_score: float,
    document_ids: list[uuid.UUID] | None = None,
    collection_id: uuid.UUID | None = None,
) -> list[RetrievedChunk]:
    """Return the top-k chunks the caller is authorized to read, best first.

    Authorization (organization + document role restrictions) is applied in the
    SQL WHERE clause, so unauthorized content is never loaded, let alone sent to
    an LLM.
    """
    query_vec = get_embedder().embed_query(query)
    distance = DocumentChunk.embedding.cosine_distance(query_vec).label("distance")
    stmt = (
        select(DocumentChunk, Document.title, distance)
        .join(Document, Document.id == DocumentChunk.document_id)
        .where(
            DocumentChunk.organization_id == ctx.org_id,
            accessible_documents_filter(ctx),
            Document.status == DocumentStatus.indexed,
        )
        .order_by(distance)
        .limit(top_k)
    )
    if document_ids:
        stmt = stmt.where(Document.id.in_(document_ids))
    if collection_id:
        stmt = stmt.where(
            Document.id.in_(
                select(CollectionDocument.document_id).where(
                    CollectionDocument.collection_id == collection_id
                )
            )
        )
    # Widen the HNSW candidate list so post-filtering by tenant still yields k rows.
    db.execute(text("SET LOCAL hnsw.ef_search = 200"))
    results = []
    for chunk, title, dist in db.execute(stmt):
        score = 1.0 - float(dist)
        if score < min_score:
            continue
        results.append(
            RetrievedChunk(
                chunk_id=chunk.id,
                document_id=chunk.document_id,
                document_title=title,
                page_number=chunk.page_number,
                content=chunk.content,
                score=round(score, 4),
            )
        )
    return results
