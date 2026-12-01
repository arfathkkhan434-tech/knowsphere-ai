"""Dispatch document processing either to Celery or to an in-process background task."""
from __future__ import annotations

import logging
import uuid

from fastapi import BackgroundTasks

from app.core.config import get_settings
from app.core.database import SessionLocal

logger = logging.getLogger(__name__)


def _run_inline(document_id: uuid.UUID) -> None:
    from app.document_processing.pipeline import process_document

    db = SessionLocal()
    try:
        process_document(db, document_id)
    finally:
        db.close()


def enqueue_processing(document_id: uuid.UUID, background: BackgroundTasks | None = None) -> str:
    if get_settings().processing_mode == "celery":
        try:
            from app.workers.tasks import process_document_task

            process_document_task.delay(str(document_id))
            return "celery"
        except Exception:
            logger.exception("Celery dispatch failed; falling back to inline processing")
    if background is not None:
        background.add_task(_run_inline, document_id)
    else:
        _run_inline(document_id)
    return "inline"
