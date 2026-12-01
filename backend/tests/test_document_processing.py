"""Unit tests: validation, extraction, cleaning and chunking (no database)."""
from __future__ import annotations

import pytest

from app.core.errors import ValidationFailedError
from app.document_processing.chunking import chunk_pages, chunk_text
from app.document_processing.cleaning import clean_text
from app.document_processing.extractors import ExtractionError, PageText, extract
from app.document_processing.validation import (
    get_extension,
    safe_display_filename,
    validate_content,
)
from tests.helpers import make_docx, make_pdf

MB = 1024 * 1024


class TestValidation:
    @pytest.mark.parametrize("name", ["a.pdf", "b.DOCX", "c.txt", "d.md", "e.csv", "f.markdown"])
    def test_allowed_extensions(self, name):
        assert get_extension(name).startswith(".")

    @pytest.mark.parametrize("name", ["virus.exe", "script.js", "noext", "page.html", "a.pdf.exe"])
    def test_rejected_extensions(self, name):
        with pytest.raises(ValidationFailedError):
            get_extension(name)

    @pytest.mark.parametrize(
        "raw,expected",
        [
            ("../../etc/passwd.txt", "passwd.txt"),
            ("..\\..\\windows\\system.ini", "system.ini"),
            ("C:\\Users\\x\\Report Q1.pdf", "Report Q1.pdf"),
            ("<script>alert(1)</script>.md", "script_.md"),
            ("", "document"),
        ],
    )
    def test_safe_filename_strips_paths(self, raw, expected):
        result = safe_display_filename(raw)
        assert "/" not in result and "\\" not in result and ".." not in result.replace("...", "")
        assert result == expected

    def test_spoofed_pdf_rejected(self):
        with pytest.raises(ValidationFailedError, match="PDF"):
            validate_content(b"MZ\x90\x00 not a pdf", ".pdf", MB)

    def test_spoofed_docx_rejected(self):
        with pytest.raises(ValidationFailedError, match="DOCX"):
            validate_content(b"plain text", ".docx", MB)

    def test_binary_text_rejected(self):
        with pytest.raises(ValidationFailedError, match="binary"):
            validate_content(b"abc\x00\x01\x02", ".txt", MB)

    def test_size_limit(self):
        with pytest.raises(ValidationFailedError, match="maximum"):
            validate_content(b"x" * (MB + 1), ".txt", MB)

    def test_empty_rejected(self):
        with pytest.raises(ValidationFailedError, match="empty"):
            validate_content(b"", ".txt", MB)


class TestExtraction:
    def test_pdf_preserves_page_numbers(self):
        data = make_pdf(["First page about leave.", "Second page about benefits."])
        pages = extract(data, ".pdf")
        assert [p.page_number for p in pages] == [1, 2]
        assert "leave" in pages[0].text and "benefits" in pages[1].text

    def test_corrupt_pdf_raises(self):
        with pytest.raises(ExtractionError):
            extract(b"%PDF-1.7 garbage that is not a pdf", ".pdf")

    def test_docx_paragraphs_and_tables(self):
        import io

        import docx

        d = docx.Document()
        d.add_heading("Benefits", level=1)
        d.add_paragraph("Dental coverage is included.")
        table = d.add_table(rows=2, cols=2)
        table.cell(0, 0).text, table.cell(0, 1).text = "Plan", "Gold"
        table.cell(1, 0).text, table.cell(1, 1).text = "Premium", "$0"
        buf = io.BytesIO()
        d.save(buf)
        text = extract(buf.getvalue(), ".docx")[0].text
        assert "Benefits" in text and "Dental coverage" in text and "Plan | Gold" in text

    def test_docx_has_no_page_number(self):
        pages = extract(make_docx(["Hello world paragraph."]), ".docx")
        assert pages[0].page_number is None

    def test_csv_rows_become_key_value_text(self):
        data = b"name,days,notes\nAnnual,24,paid\nSick,10,\n"
        text = extract(data, ".csv")[0].text
        assert "Row 1: name: Annual; days: 24; notes: paid" in text
        assert "Row 2: name: Sick; days: 10" in text

    def test_text_and_markdown_encodings(self):
        assert extract("Café policy".encode("utf-8-sig"), ".txt")[0].text == "Café policy"
        assert "# Title" in extract(b"# Title\n\nBody", ".md")[0].text
        assert extract("Résumé".encode("cp1252"), ".txt")[0].text == "Résumé"


class TestCleaning:
    def test_normalises_whitespace_and_hyphenation(self):
        raw = "Employ-\nees  receive\t\t24 days.\r\n\r\n\r\n\r\nNext\x00 para"
        assert clean_text(raw) == "Employees receive 24 days.\n\nNext para"


class TestChunking:
    def test_short_text_single_chunk(self):
        assert chunk_text("Short paragraph.", 500, 50) == ["Short paragraph."]

    def test_chunks_respect_size(self):
        text = " ".join(f"Sentence number {i} talks about policy item {i}." for i in range(200))
        chunks = chunk_text(text, 400, 60)
        assert len(chunks) > 5
        assert all(len(c) <= 400 for c in chunks)

    def test_overlap_carries_context(self):
        text = "\n\n".join(f"Paragraph {i}. " + "word " * 40 for i in range(10))
        chunks = chunk_text(text, 300, 80)
        overlaps = sum(1 for a, b in zip(chunks, chunks[1:]) if a[-30:].split()[-1] in b)
        assert overlaps >= len(chunks) // 2

    def test_all_content_preserved(self):
        words = [f"w{i}" for i in range(1500)]
        chunks = chunk_text(" ".join(words), 250, 40)
        joined = " ".join(chunks)
        assert all(w in joined for w in words)

    def test_invalid_params(self):
        with pytest.raises(ValueError):
            chunk_text("x", 50, 10)
        with pytest.raises(ValueError):
            chunk_text("x", 500, 300)

    def test_chunk_pages_keeps_page_numbers_and_indexes(self):
        pages = [PageText(1, "Page one text. " * 30), PageText(2, "Page two text. " * 30)]
        chunks = chunk_pages(pages, 200, 30)
        assert [c.index for c in chunks] == list(range(len(chunks)))
        assert {c.page_number for c in chunks} == {1, 2}
        assert all("one" in c.text for c in chunks if c.page_number == 1)

    def test_tiny_fragments_dropped(self):
        assert chunk_pages([PageText(3, "12")], 200, 20) == []
