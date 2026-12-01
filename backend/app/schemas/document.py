from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import BaseModel, Field, field_validator

from app.models import DocumentStatus
from app.schemas.common import ORMModel
from app.security.permissions import RoleName


def _clean_tags(v: list[str] | None) -> list[str] | None:
    if v is None:
        return v
    tags = []
    for t in v:
        t = t.strip().lower()[:50]
        if t and t not in tags:
            tags.append(t)
    return tags[:20]


class DocumentOut(ORMModel):
    id: uuid.UUID
    title: str
    original_filename: str
    file_extension: str
    content_type: str | None
    size_bytes: int
    sha256: str
    status: DocumentStatus
    error_message: str | None
    category: str | None
    tags: list[str]
    description: str | None
    allowed_roles: list[str]
    page_count: int | None
    chunk_count: int
    embedding_model: str | None
    uploaded_by_id: uuid.UUID | None
    indexed_at: datetime | None
    created_at: datetime
    updated_at: datetime


class DocumentUpdate(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=300)
    category: str | None = Field(default=None, max_length=100)
    description: str | None = Field(default=None, max_length=5000)
    tags: list[str] | None = None
    allowed_roles: list[RoleName] | None = None

    _tags = field_validator("tags")(_clean_tags)


class ChunkOut(ORMModel):
    id: uuid.UUID
    chunk_index: int
    page_number: int | None
    content: str
    char_count: int


class CollectionCreate(BaseModel):
    name: str = Field(min_length=1, max_length=150)
    description: str | None = Field(default=None, max_length=2000)
    color: str | None = Field(default=None, pattern=r"^#[0-9a-fA-F]{6}$")


class CollectionUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=150)
    description: str | None = Field(default=None, max_length=2000)
    color: str | None = Field(default=None, pattern=r"^#[0-9a-fA-F]{6}$")


class CollectionOut(BaseModel):
    id: uuid.UUID
    name: str
    description: str | None
    color: str | None
    document_count: int
    documents: list[uuid.UUID]
    created_at: datetime


class CollectionDocumentsUpdate(BaseModel):
    document_ids: list[uuid.UUID] = Field(min_length=1, max_length=200)
