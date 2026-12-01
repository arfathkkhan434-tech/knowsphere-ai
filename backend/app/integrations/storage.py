"""File storage backends: local filesystem (dev) and S3-compatible (deployment).

Storage keys are always generated server-side ("<org_id>/<uuid><ext>"); user
filenames are never used as paths. Keys are still validated to prevent traversal.
"""
from __future__ import annotations

import re
import uuid
from functools import lru_cache
from pathlib import Path
from typing import Protocol

from app.core.config import get_settings
from app.core.errors import ConfigurationError, ValidationFailedError

_KEY_RE = re.compile(r"^[0-9a-f\-]{36}/[0-9a-f]{32}\.[a-z0-9]{1,8}$")


def make_storage_key(organization_id: uuid.UUID, extension: str) -> str:
    return f"{organization_id}/{uuid.uuid4().hex}{extension.lower()}"


def _validate_key(key: str) -> str:
    if not _KEY_RE.match(key):
        raise ValidationFailedError("Invalid storage key.")
    return key


class StorageBackend(Protocol):
    def save(self, key: str, data: bytes) -> None: ...
    def read(self, key: str) -> bytes: ...
    def delete(self, key: str) -> None: ...


class LocalStorage:
    def __init__(self, root: Path):
        self.root = root.resolve()
        self.root.mkdir(parents=True, exist_ok=True)

    def _path(self, key: str) -> Path:
        path = (self.root / _validate_key(key)).resolve()
        if not path.is_relative_to(self.root):  # defence in depth against traversal
            raise ValidationFailedError("Invalid storage path.")
        return path

    def save(self, key: str, data: bytes) -> None:
        path = self._path(key)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)

    def read(self, key: str) -> bytes:
        return self._path(key).read_bytes()

    def delete(self, key: str) -> None:
        self._path(key).unlink(missing_ok=True)


class S3Storage:
    """S3-compatible storage (AWS S3, MinIO, Cloudflare R2...). Requires `boto3`."""

    def __init__(self, bucket: str, endpoint_url: str | None, region: str | None):
        try:
            import boto3  # type: ignore[import-not-found]
        except ImportError as exc:  # pragma: no cover - optional dependency
            raise ConfigurationError(
                "STORAGE_BACKEND=s3 requires the 'boto3' package (pip install boto3)."
            ) from exc
        self.bucket = bucket
        self.client = boto3.client("s3", endpoint_url=endpoint_url, region_name=region)

    def save(self, key: str, data: bytes) -> None:
        self.client.put_object(Bucket=self.bucket, Key=_validate_key(key), Body=data)

    def read(self, key: str) -> bytes:
        obj = self.client.get_object(Bucket=self.bucket, Key=_validate_key(key))
        return obj["Body"].read()

    def delete(self, key: str) -> None:
        self.client.delete_object(Bucket=self.bucket, Key=_validate_key(key))


class DatabaseStorage:
    """Keeps original files in PostgreSQL (table stored_files). Suited to hosts whose disk
    is ephemeral (e.g. free web services); fine for demo-sized document sets."""

    def save(self, key: str, data: bytes) -> None:
        from app.core.database import session_scope
        from app.models.storage import StoredFile

        with session_scope() as db:
            db.merge(StoredFile(key=_validate_key(key), data=data))

    def read(self, key: str) -> bytes:
        from app.core.database import session_scope
        from app.models.storage import StoredFile

        with session_scope() as db:
            row = db.get(StoredFile, _validate_key(key))
            if row is None:
                raise FileNotFoundError(key)
            return bytes(row.data)

    def delete(self, key: str) -> None:
        from app.core.database import session_scope
        from app.models.storage import StoredFile

        with session_scope() as db:
            row = db.get(StoredFile, _validate_key(key))
            if row is not None:
                db.delete(row)


@lru_cache
def get_storage() -> StorageBackend:
    s = get_settings()
    if s.storage_backend == "s3":
        if not s.s3_bucket:
            raise ConfigurationError("S3_BUCKET must be set when STORAGE_BACKEND=s3.")
        return S3Storage(s.s3_bucket, s.s3_endpoint_url, s.s3_region)
    if s.storage_backend == "database":
        return DatabaseStorage()
    return LocalStorage(s.storage_dir)
