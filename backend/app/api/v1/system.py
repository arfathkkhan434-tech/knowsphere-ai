"""System status and non-secret configuration (never returns keys/passwords)."""
from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.database import get_db
from app.security.deps import AuthContext, get_auth_context

router = APIRouter(prefix="/system", tags=["system"])


def _redis_ok(url: str) -> bool:
    try:
        import redis

        return bool(redis.Redis.from_url(url, socket_connect_timeout=1, socket_timeout=1).ping())
    except Exception:
        return False


@router.get("/public-config")
def public_config():
    """Unauthenticated, non-sensitive settings the sign-in page needs."""
    s = get_settings()
    return {
        "app_name": s.app_name,
        "allow_public_registration": s.allow_public_registration,
        "public_demo_notice": s.public_demo_notice,
    }


@router.get("/status")
def system_status(_: AuthContext = Depends(get_auth_context), db: Session = Depends(get_db)):
    s = get_settings()
    try:
        db.execute(text("SELECT 1"))
        vector = db.scalar(text("SELECT extversion FROM pg_extension WHERE extname = 'vector'"))
        db_ok = True
    except Exception:
        db_ok, vector = False, None
    return {
        "database": {"ok": db_ok, "pgvector": vector},
        "processing": {
            "mode": s.processing_mode,
            "redis_ok": _redis_ok(s.redis_url) if s.processing_mode == "celery" else None,
        },
        "embeddings": {"provider": s.embedding_provider, "model": s.embedding_model if
                       s.embedding_provider == "sentence-transformers" else f"hash-{s.embedding_dim}",
                       "dimension": s.embedding_dim},
        "llm": {
            "provider": s.llm_provider,
            "model": s.llm_model if s.llm_provider != "none" else None,
            "configured": s.llm_configured,
            "base_url_set": bool(s.llm_base_url) if s.llm_provider == "openai" else None,
            "api_key_set": bool(s.llm_api_key) if s.llm_provider == "openai" else None,
        },
        "limits": {"max_upload_mb": s.max_upload_mb, "chunk_size": s.chunk_size,
                   "chunk_overlap": s.chunk_overlap},
        "environment": s.environment,
    }
