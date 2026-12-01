from __future__ import annotations

import uuid

from app.core.database import SessionLocal
from app.document_processing.pipeline import process_document
from app.workers.celery_app import celery_app


@celery_app.task(name="documents.process", bind=True, max_retries=2, default_retry_delay=10)
def process_document_task(self, document_id: str) -> str:
    db = SessionLocal()
    try:
        doc = process_document(db, uuid.UUID(document_id))
        return doc.status.value if doc else "missing"
    finally:
        db.close()
