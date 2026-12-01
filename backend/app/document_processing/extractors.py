"""Text extraction for PDF, DOCX, TXT, Markdown and CSV, preserving page numbers
where the format has them (PDF)."""
from __future__ import annotations

import csv
import io
from dataclasses import dataclass

from app.document_processing.validation import decode_text


@dataclass(frozen=True)
class PageText:
    page_number: int | None
    text: str


class ExtractionError(Exception):
    pass


def extract_pdf(data: bytes) -> list[PageText]:
    import pymupdf

    try:
        with pymupdf.open(stream=data, filetype="pdf") as pdf:
            if pdf.needs_pass:
                raise ExtractionError("PDF is password protected.")
            return [
                PageText(page_number=i + 1, text=page.get_text("text"))
                for i, page in enumerate(pdf)
            ]
    except ExtractionError:
        raise
    except Exception as exc:
        raise ExtractionError("Could not read PDF content.") from exc


def extract_docx(data: bytes) -> list[PageText]:
    import docx

    try:
        document = docx.Document(io.BytesIO(data))
    except Exception as exc:
        raise ExtractionError("Could not read DOCX content.") from exc
    parts: list[str] = []
    for para in document.paragraphs:
        text = para.text.strip()
        if not text:
            continue
        style = (para.style.name or "").lower() if para.style is not None else ""
        parts.append(f"\n{text}\n" if style.startswith("heading") else text)
    for table in document.tables:
        for row in table.rows:
            cells = [c.text.strip() for c in row.cells]
            if any(cells):
                parts.append(" | ".join(cells))
    # DOCX has no reliable page boundaries; page_number is unknown.
    return [PageText(page_number=None, text="\n".join(parts))]


def extract_text(data: bytes) -> list[PageText]:
    return [PageText(page_number=None, text=decode_text(data))]


def extract_csv(data: bytes) -> list[PageText]:
    text = decode_text(data)
    try:
        dialect = csv.Sniffer().sniff(text[:4096], delimiters=",;\t|")
    except csv.Error:
        dialect = csv.excel
    rows = list(csv.reader(io.StringIO(text), dialect))
    if not rows:
        return [PageText(None, "")]
    header, body = rows[0], rows[1:]
    lines = []
    for idx, row in enumerate(body, start=1):
        pairs = [f"{h.strip()}: {v.strip()}" for h, v in zip(header, row) if v.strip()]
        if pairs:
            lines.append(f"Row {idx}: " + "; ".join(pairs))
    if not body:
        lines.append("Columns: " + ", ".join(header))
    return [PageText(None, "\n".join(lines))]


_EXTRACTORS = {
    ".pdf": extract_pdf,
    ".docx": extract_docx,
    ".txt": extract_text,
    ".md": extract_text,
    ".markdown": extract_text,
    ".csv": extract_csv,
}


def extract(data: bytes, extension: str) -> list[PageText]:
    try:
        extractor = _EXTRACTORS[extension]
    except KeyError as exc:
        raise ExtractionError(f"No extractor for '{extension}'.") from exc
    return extractor(data)
