"""Structure-aware overlapping text chunking.

Text is split into paragraphs, then sentences, then (if still too long) hard
windows; pieces are packed greedily up to `chunk_size` characters, and each new
chunk starts with up to `overlap` characters carried over from the previous one.
Chunks never cross page boundaries so page citations stay exact.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

from app.document_processing.extractors import PageText

_SENTENCE_SPLIT = re.compile(r"(?<=[.!?])\s+(?=[A-Z0-9\"'(\[])")


@dataclass(frozen=True)
class Chunk:
    index: int
    page_number: int | None
    text: str


def _split_long(piece: str, size: int, overlap: int) -> list[str]:
    out, start = [], 0
    while start < len(piece):
        end = min(len(piece), start + size)
        if end < len(piece):  # prefer breaking on whitespace
            space = piece.rfind(" ", start + size // 2, end)
            if space > start:
                end = space
        out.append(piece[start:end].strip())
        if end >= len(piece):
            break
        start = max(start + 1, end - overlap)
    return [p for p in out if p]


def _segments(text: str, size: int, overlap: int) -> list[str]:
    segs: list[str] = []
    for para in re.split(r"\n\s*\n", text):
        para = para.strip()
        if not para:
            continue
        if len(para) <= size:
            segs.append(para)
            continue
        for sent in _SENTENCE_SPLIT.split(para):
            sent = sent.strip()
            if not sent:
                continue
            segs.extend([sent] if len(sent) <= size else _split_long(sent, size, overlap))
    return segs


def _tail(text: str, overlap: int) -> str:
    if overlap <= 0 or len(text) <= overlap:
        return text if overlap > 0 else ""
    tail = text[-overlap:]
    # Prefer starting the overlap at a sentence/line boundary so chunks read cleanly.
    boundary = max(tail.find(". ") + 2 if tail.find(". ") >= 0 else -1, tail.find("\n") + 1)
    if 0 < boundary < len(tail) - 20:
        return tail[boundary:].lstrip()
    space = tail.find(" ")
    return tail[space + 1 :] if 0 <= space < len(tail) - 1 else tail


def chunk_text(text: str, chunk_size: int, overlap: int) -> list[str]:
    if chunk_size < 100:
        raise ValueError("chunk_size must be at least 100 characters")
    if not 0 <= overlap < chunk_size // 2:
        raise ValueError("overlap must be >= 0 and less than half of chunk_size")
    chunks: list[str] = []
    current = ""
    for seg in _segments(text, chunk_size, overlap):
        sep = "\n" if current else ""
        if len(current) + len(sep) + len(seg) <= chunk_size:
            current = f"{current}{sep}{seg}"
            continue
        if current:
            chunks.append(current)
            carry = _tail(current, overlap)
            current = f"{carry}\n{seg}" if carry and len(carry) + 1 + len(seg) <= chunk_size else seg
        else:
            current = seg
    if current:
        chunks.append(current)
    return chunks


def chunk_pages(pages: list[PageText], chunk_size: int, overlap: int) -> list[Chunk]:
    result: list[Chunk] = []
    for page in pages:
        for piece in chunk_text(page.text, chunk_size, overlap):
            if len(piece.strip()) < 20:  # skip near-empty fragments (page numbers etc.)
                continue
            result.append(Chunk(index=len(result), page_number=page.page_number, text=piece))
    return result
