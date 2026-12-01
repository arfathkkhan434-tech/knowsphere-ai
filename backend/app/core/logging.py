"""Logging setup with a redaction filter so secrets never reach log output."""
from __future__ import annotations

import logging
import re

_REDACT = re.compile(
    r"(?i)(password|secret|api[_-]?key|token|authorization)(\"?\s*[:=]\s*\"?)([^\s\",}]+)"
)


class RedactingFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        try:
            msg = record.getMessage()
        except Exception:  # pragma: no cover - malformed log args
            return True
        redacted = _REDACT.sub(r"\1\2***", msg)
        if redacted != msg:
            record.msg, record.args = redacted, ()
        return True


def configure_logging(level: str = "INFO") -> None:
    handler = logging.StreamHandler()
    handler.setFormatter(
        logging.Formatter("%(asctime)s %(levelname)-7s %(name)s: %(message)s")
    )
    handler.addFilter(RedactingFilter())
    root = logging.getLogger()
    root.handlers = [handler]
    root.setLevel(level.upper())
    # Quiet noisy libraries.
    for name in ("httpx", "httpx2", "sentence_transformers", "urllib3", "multipart"):
        logging.getLogger(name).setLevel(logging.WARNING)
