"""KnowSphere AI - FastAPI application entry point.

Run locally:  uvicorn app.main:app --reload --app-dir backend
"""
from __future__ import annotations

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import text

from app.api.v1.router import api_router
from app.core.config import get_settings
from app.core.database import engine
from app.core.errors import register_exception_handlers
from app.core.logging import configure_logging
from app.middleware.rate_limit import RateLimitMiddleware
from app.middleware.security import RequestContextMiddleware

settings = get_settings()
configure_logging(settings.log_level)
logger = logging.getLogger("knowsphere")


@asynccontextmanager
async def lifespan(_: FastAPI):
    if settings.secret_key == "change-me-in-.env":
        if settings.environment == "production":
            raise RuntimeError("SECRET_KEY must be set in production.")
        logger.warning("SECRET_KEY is the insecure default - set it in .env")
    if not settings.llm_configured:
        logger.info("LLM provider not configured (LLM_PROVIDER=%s); answers will be extractive.",
                    settings.llm_provider)
    yield


app = FastAPI(
    title="KnowSphere AI API",
    version="1.0.0",
    description="Enterprise knowledge intelligence platform (multi-tenant RAG).",
    lifespan=lifespan,
    docs_url="/docs" if settings.api_docs_enabled else None,
    redoc_url="/redoc" if settings.api_docs_enabled else None,
    openapi_url="/openapi.json" if settings.api_docs_enabled else None,
)
register_exception_handlers(app)
app.add_middleware(
    RateLimitMiddleware,
    per_minute=settings.rate_limit_per_minute,
    auth_per_minute=settings.auth_rate_limit_per_minute,
    enabled=settings.environment != "test",
)
app.add_middleware(RequestContextMiddleware)
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["Authorization", "Content-Type", "X-Request-ID"],
)
app.include_router(api_router, prefix=settings.api_v1_prefix)


@app.get("/health", tags=["system"])
def health():
    try:
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
        db = "ok"
    except Exception:
        db = "unavailable"
    return {"status": "ok" if db == "ok" else "degraded", "database": db, "version": app.version}
