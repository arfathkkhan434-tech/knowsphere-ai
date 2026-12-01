"""Embedding providers.

* sentence-transformers (default): local model, no paid API required.
* hash: deterministic lexical hashing embedder. No model download; used for tests
  and constrained environments. Lower quality than a neural model.
"""
from __future__ import annotations

import hashlib
import logging
import math
import re
import threading
from functools import lru_cache
from typing import Protocol

from app.core.config import get_settings
from app.core.errors import ConfigurationError

logger = logging.getLogger(__name__)


class Embedder(Protocol):
    name: str
    dim: int

    def embed_documents(self, texts: list[str]) -> list[list[float]]: ...
    def embed_query(self, text: str) -> list[float]: ...


class SentenceTransformerEmbedder:
    def __init__(self, model_name: str, dim: int, batch_size: int = 32, query_prefix: str = ""):
        self.query_prefix = query_prefix
        self.name = model_name
        self.dim = dim
        self.batch_size = batch_size
        self._model = None
        self._lock = threading.Lock()

    @property
    def model(self):
        if self._model is None:
            with self._lock:
                if self._model is None:
                    from sentence_transformers import SentenceTransformer

                    logger.info("Loading embedding model %s", self.name)
                    model = SentenceTransformer(self.name, device="cpu")
                    get_dim = getattr(model, "get_embedding_dimension", None) or getattr(
                        model, "get_sentence_embedding_dimension"
                    )
                    actual = get_dim()
                    if actual != self.dim:
                        raise ConfigurationError(
                            f"Embedding model '{self.name}' produces {actual}-dimensional "
                            f"vectors but EMBEDDING_DIM={self.dim}. Update EMBEDDING_DIM and "
                            "re-run migrations / re-index documents."
                        )
                    self._model = model
        return self._model

    def _encode(self, texts: list[str]) -> list[list[float]]:
        vectors = self.model.encode(
            texts,
            batch_size=self.batch_size,
            normalize_embeddings=True,
            show_progress_bar=False,
            convert_to_numpy=True,
        )
        return vectors.tolist()

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return self._encode(texts) if texts else []

    def embed_query(self, text: str) -> list[float]:
        return self._encode([f"{self.query_prefix}{text}"])[0]


_TOKEN = re.compile(r"[a-z0-9]+")
_STOP = frozenset(
    "a an the and or of to in on for is are was were be been with by at as it this that "
    "what which who how do does can i my our your we you they their from".split()
)


class HashEmbedder:
    """Feature-hashing bag-of-words (unigrams + bigrams), L2-normalised."""

    def __init__(self, dim: int):
        self.name = f"hash-{dim}"
        self.dim = dim

    def _vector(self, text: str) -> list[float]:
        tokens = [t for t in _TOKEN.findall(text.lower()) if t not in _STOP]
        features = tokens + [f"{a}_{b}" for a, b in zip(tokens, tokens[1:])]
        vec = [0.0] * self.dim
        for feat in features:
            h = int.from_bytes(hashlib.blake2b(feat.encode(), digest_size=8).digest(), "big")
            vec[h % self.dim] += 1.0 if (h >> 63) & 1 else -1.0
        norm = math.sqrt(sum(v * v for v in vec))
        if norm == 0:
            vec[0] = 1.0
            return vec
        return [v / norm for v in vec]

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return [self._vector(t) for t in texts]

    def embed_query(self, text: str) -> list[float]:
        return self._vector(text)


@lru_cache
def get_embedder() -> Embedder:
    s = get_settings()
    if s.embedding_provider == "hash":
        return HashEmbedder(s.embedding_dim)
    return SentenceTransformerEmbedder(
        s.embedding_model, s.embedding_dim, s.embedding_batch_size, s.embedding_query_prefix
    )
