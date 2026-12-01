"""Upload validation: extension allow-list, size limits, content sniffing."""
from __future__ import annotations

import re
import unicodedata
from pathlib import PurePath

from app.core.errors import ValidationFailedError

ALLOWED_EXTENSIONS: dict[str, str] = {
    ".pdf": "application/pdf",
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".txt": "text/plain",
    ".md": "text/markdown",
    ".markdown": "text/markdown",
    ".csv": "text/csv",
}
TEXT_EXTENSIONS = {".txt", ".md", ".markdown", ".csv"}


def safe_display_filename(filename: str | None) -> str:
    """Strip directories and unsafe characters from a client-supplied filename.
    Used only for display/metadata - never as a storage path."""
    name = PurePath((filename or "").replace("\\", "/")).name
    name = unicodedata.normalize("NFKC", name)
    name = re.sub(r"[^\w.\- ()&,]+", "_", name).strip(" .")
    return name[:200] or "document"


def get_extension(filename: str) -> str:
    ext = PurePath(filename).suffix.lower()
    if ext not in ALLOWED_EXTENSIONS:
        allowed = ", ".join(sorted(e for e in ALLOWED_EXTENSIONS if e != ".markdown"))
        raise ValidationFailedError(f"Unsupported file type '{ext or 'none'}'. Allowed: {allowed}.")
    return ext


def validate_content(data: bytes, extension: str, max_bytes: int) -> None:
    if not data:
        raise ValidationFailedError("The uploaded file is empty.")
    if len(data) > max_bytes:
        raise ValidationFailedError(
            f"File exceeds the maximum upload size of {max_bytes // (1024 * 1024)} MB."
        )
    if extension == ".pdf" and not data[:1024].lstrip().startswith(b"%PDF"):
        raise ValidationFailedError("File content is not a valid PDF.")
    if extension == ".docx" and not data.startswith(b"PK\x03\x04"):
        raise ValidationFailedError("File content is not a valid DOCX document.")
    if extension in TEXT_EXTENSIONS:
        if b"\x00" in data[:8192]:
            raise ValidationFailedError("Text file appears to be binary.")
        decode_text(data)


def decode_text(data: bytes) -> str:
    for encoding in ("utf-8-sig", "utf-16"):
        try:
            text = data.decode(encoding)
            if encoding == "utf-16" and not data.startswith((b"\xff\xfe", b"\xfe\xff")):
                continue
            return text
        except UnicodeDecodeError:
            continue
    try:
        return data.decode("cp1252")
    except UnicodeDecodeError as exc:
        raise ValidationFailedError("Text file encoding is not supported (use UTF-8).") from exc
