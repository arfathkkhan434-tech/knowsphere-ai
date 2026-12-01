"""Cloud mode: API embeddings, database file storage, managed-Postgres URL handling."""
from __future__ import annotations

import json
import math
import uuid

import httpx
import pytest

from app.core.config import Settings
from app.core.errors import ConfigurationError
from app.integrations.storage import DatabaseStorage, make_storage_key
from app.rag.embeddings import ApiEmbedder


def _embedder(handler, dim=4, batch=2):
    return ApiEmbedder("https://emb.test/v1", "key", "emb-model", dim, batch_size=batch,
                       query_prefix="q: ", transport=httpx.MockTransport(handler), retry_delays=(0, 0))


def test_api_embedder_batches_normalises_and_sends_dimensions():
    calls = []

    def handler(request):
        body = json.loads(request.content)
        calls.append(body)
        assert request.headers["authorization"] == "Bearer key"
        return httpx.Response(200, json={"data": [
            {"index": i, "embedding": [3.0, 4.0, 0.0, 0.0]} for i, _ in enumerate(body["input"])]})

    e = _embedder(handler)
    vecs = e.embed_documents(["a", "b", "c"])
    assert len(vecs) == 3 and len(calls) == 2  # batch size 2
    assert all(c["dimensions"] == 4 and c["model"] == "emb-model" for c in calls)
    assert math.isclose(math.sqrt(sum(x * x for x in vecs[0])), 1.0)
    e.embed_query("hello")
    assert calls[-1]["input"] == ["q: hello"]


def test_api_embedder_retries_then_succeeds():
    n = []

    def handler(request):
        n.append(1)
        if len(n) == 1:
            return httpx.Response(429, json={})
        return httpx.Response(200, json={"data": [{"index": 0, "embedding": [1.0, 0, 0, 0]}]})

    assert _embedder(handler).embed_query("x") == [1.0, 0, 0, 0]
    assert len(n) == 2


def test_api_embedder_rejects_wrong_dimension_and_bad_key():
    with pytest.raises(ConfigurationError, match="dimensions"):
        _embedder(lambda r: httpx.Response(200, json={"data": [{"index": 0, "embedding": [1.0] * 3}]})).embed_query("x")
    with pytest.raises(ConfigurationError, match="rejected"):
        _embedder(lambda r: httpx.Response(401, json={})).embed_query("x")


@pytest.mark.parametrize("raw", [
    "postgres://u:p@host.neon.tech/db?sslmode=require",
    "postgresql://u:p@host.neon.tech/db?sslmode=require",
    "postgresql+psycopg://u:p@host.neon.tech/db?sslmode=require",
])
def test_managed_postgres_urls_use_psycopg(raw):
    assert Settings(database_url=raw).database_url == "postgresql+psycopg://u:p@host.neon.tech/db?sslmode=require"


def test_database_storage_roundtrip(db_clean):
    store = DatabaseStorage()
    key = make_storage_key(uuid.uuid4(), ".txt")
    store.save(key, b"hello world")
    assert store.read(key) == b"hello world"
    store.save(key, b"replaced")
    assert store.read(key) == b"replaced"
    store.delete(key)
    with pytest.raises(FileNotFoundError):
        store.read(key)
    store.delete(key)  # idempotent
