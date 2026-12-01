"""Document indexing pipeline: read -> extract -> clean -> chunk -> embed -> store."""
from __future__ import annotations

import logging
import uuid

from sqlalchemy import delete
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.errors import AppError
from app.document_processing.chunking import chunk_pages
from app.document_processing.cleaning import clean_text
from app.document_processing.extractors import ExtractionError, PageText, extract
from app.integrations.storage import get_storage
from app.models import Document, DocumentChunk, DocumentStatus, Organization
from app.models.base import utcnow
from app.rag.embeddings import get_embedder
from app.services.audit import record_audit, record_usage

logger = logging.getLogger(__name__)


def chunking_params(org: Organization | None) -> tuple[int, int]:
    s = get_settings()
    cfg = (org.settings or {}) if org else {}
    return int(cfg.get("chunk_size", s.chunk_size)), int(cfg.get("chunk_overlap", s.chunk_overlap))


def process_document(db: Session, document_id: uuid.UUID) -> Document | None:
    """Index a document. Safe to re-run (re-indexing replaces existing chunks)."""
    doc = db.get(Document, document_id)
    if doc is None:
        logger.warning("process_document: document %s no longer exists", document_id)
        return None

    doc.status = DocumentStatus.processing
    doc.error_message = None
    db.commit()

    try:
        data = get_storage().read(doc.storage_key)
        pages = extract(data, doc.file_extension)
        pages = [PageText(p.page_number, clean_text(p.text)) for p in pages]
        pages = [p for p in pages if p.text]
        if not pages:
            raise ExtractionError(
                "No extractable text found. Scanned/image-only files need OCR before upload."
            )
        size, overlap = chunking_params(db.get(Organization, doc.organization_id))
        chunks = chunk_pages(pages, size, overlap)
        if not chunks:
            raise ExtractionError("Document text was too short to index.")

        embedder = get_embedder()
        vectors = embedder.embed_documents([f"{doc.title}\n{c.text}" for c in chunks])

        db.execute(delete(DocumentChunk).where(DocumentChunk.document_id == doc.id))
        db.add_all(
            DocumentChunk(
                document_id=doc.id,
                organization_id=doc.organization_id,
                chunk_index=c.index,
                page_number=c.page_number,
                content=c.text,
                char_count=len(c.text),
                embedding=vec,
            )
            for c, vec in zip(chunks, vectors)
        )
        pdf_pages = [p.page_number for p in pages if p.page_number]
        doc.page_count = max(pdf_pages) if pdf_pages else None
        doc.chunk_count = len(chunks)
        doc.embedding_model = embedder.name
        doc.status = DocumentStatus.indexed
        doc.indexed_at = utcnow()
        record_usage(
            db,
            organization_id=doc.organization_id,
            user_id=doc.uploaded_by_id,
            kind="embedding",
            provider=get_settings().embedding_provider,
            model=embedder.name,
            prompt_tokens=sum(len(c.text) for c in chunks) // 4,
        )
        record_audit(
            db,
            "document.indexed",
            organization_id=doc.organization_id,
            user_id=doc.uploaded_by_id,
            resource_type="document",
            resource_id=doc.id,
            details={"chunks": len(chunks), "pages": doc.page_count},
        )
        db.commit()
        logger.info("Indexed document %s (%d chunks)", doc.id, len(chunks))
    except Exception as exc:
        db.rollback()
        doc = db.get(Document, document_id)
        if doc is None:
            return None
        if isinstance(exc, (ExtractionError, AppError)):
            message = str(exc)
        else:
            logger.exception("Unexpected failure while indexing document %s", document_id)
            message = "Processing failed due to an internal error. Try re-indexing."
        doc.status = DocumentStatus.failed
        doc.error_message = message[:1000]
        record_audit(
            db,
            "document.index_failed",
            organization_id=doc.organization_id,
            user_id=doc.uploaded_by_id,
            resource_type="document",
            resource_id=doc.id,
            details={"error": message[:300]},
        )
        db.commit()
    return doc
