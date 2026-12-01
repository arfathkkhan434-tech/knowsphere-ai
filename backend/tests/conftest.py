"""Test configuration.

Database-backed tests need a PostgreSQL server with pgvector. Point
TEST_DATABASE_URL at a *disposable* database (its schema is dropped and recreated):

    TEST_DATABASE_URL=postgresql+psycopg://knowsphere:knowsphere@localhost:5432/knowsphere_test

If the database is unreachable, DB tests are skipped with a clear message and the
pure unit tests still run.
"""
from __future__ import annotations

import os
import shutil
import tempfile
from pathlib import Path

import pytest

_STORAGE = Path(tempfile.mkdtemp(prefix="knowsphere-test-storage-"))
os.environ.update(
    {
        "ENVIRONMENT": "test",
        "DATABASE_URL": os.environ.get(
            "TEST_DATABASE_URL",
            "postgresql+psycopg://knowsphere:knowsphere@localhost:5432/knowsphere_test",
        ),
        "SECRET_KEY": "test-secret-key-with-enough-length-for-hs256-0123456789",
        "EMBEDDING_PROVIDER": "hash",
        "EMBEDDING_DIM": "384",
        "LLM_PROVIDER": "none",
        "PROCESSING_MODE": "inline",
        "STORAGE_BACKEND": "local",
        "STORAGE_DIR": str(_STORAGE),
        "RETRIEVAL_MIN_SCORE": "0.2",
        "LOG_LEVEL": "WARNING",
    }
)

from sqlalchemy import text  # noqa: E402

from app.core.database import engine  # noqa: E402

_DB_STATE: dict = {}


def _db_available() -> bool:
    if "ok" not in _DB_STATE:
        try:
            with engine.connect() as conn:
                conn.execute(text("SELECT 1"))
            _DB_STATE["ok"] = True
        except Exception as exc:  # pragma: no cover - environment dependent
            _DB_STATE["ok"] = False
            _DB_STATE["error"] = str(exc).splitlines()[0]
    return _DB_STATE["ok"]


def _migrate() -> None:
    from alembic import command
    from alembic.config import Config

    with engine.begin() as conn:
        conn.execute(text("DROP SCHEMA IF EXISTS public CASCADE"))
        conn.execute(text("CREATE SCHEMA public"))
    cfg = Config(str(Path(__file__).resolve().parents[1] / "alembic.ini"))
    cfg.set_main_option("sqlalchemy.url", os.environ["DATABASE_URL"])
    command.upgrade(cfg, "head")


@pytest.fixture(scope="session")
def database():
    if not _db_available():
        pytest.skip(f"PostgreSQL not reachable at TEST_DATABASE_URL ({_DB_STATE.get('error')})")
    _migrate()
    yield engine


_TABLES = (
    "stored_files, citations, messages, conversations, collection_documents, collections, document_chunks, "
    "documents, usage_records, audit_logs, invitations, auth_tokens, memberships, users, organizations"
)


@pytest.fixture
def db_clean(database):
    with database.begin() as conn:
        conn.execute(text(f"TRUNCATE {_TABLES} RESTART IDENTITY CASCADE"))
    yield


@pytest.fixture
def client(db_clean):
    from fastapi.testclient import TestClient

    from app.main import app

    with TestClient(app) as c:
        yield c


@pytest.fixture
def db_session(db_clean):
    from app.core.database import SessionLocal

    s = SessionLocal()
    try:
        yield s
    finally:
        s.close()


def pytest_sessionfinish(session, exitstatus):
    shutil.rmtree(_STORAGE, ignore_errors=True)
