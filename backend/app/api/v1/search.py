from __future__ import annotations

import time

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.rag.answer import retrieval_settings
from app.rag.embeddings import get_embedder
from app.rag.retrieval import retrieve
from app.schemas.chat import SearchRequest, SearchResponse
from app.security.deps import AuthContext, require_permission
from app.security.permissions import Perm
from app.services.audit import record_usage

router = APIRouter(prefix="/search", tags=["search"])


@router.post("", response_model=SearchResponse)
def semantic_search(
    req: SearchRequest,
    ctx: AuthContext = Depends(require_permission(Perm.search_use)),
    db: Session = Depends(get_db),
):
    started = time.perf_counter()
    _, default_min = retrieval_settings(ctx)
    # Search shows weaker matches than chat (users judge relevance themselves).
    min_score = req.min_score if req.min_score is not None else max(0.0, default_min - 0.1)
    hits = retrieve(
        db, ctx, req.query.strip(), top_k=req.top_k, min_score=min_score,
        document_ids=req.document_ids, collection_id=req.collection_id,
    )
    record_usage(db, organization_id=ctx.org_id, user_id=ctx.user.id, kind="search",
                 provider="embedding", model=get_embedder().name, retrieved_chunks=len(hits),
                 top_score=hits[0].score if hits else None)
    db.commit()
    return SearchResponse(
        query=req.query,
        hits=[h.__dict__ for h in hits],
        took_ms=int((time.perf_counter() - started) * 1000),
    )
