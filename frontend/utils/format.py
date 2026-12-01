from __future__ import annotations

from datetime import datetime, timezone


def parse_dt(value: str | None) -> datetime | None:
    if not value:
        return None
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def relative_time(value: str | None) -> str:
    dt = parse_dt(value)
    if dt is None:
        return "—"
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    seconds = int((datetime.now(timezone.utc) - dt).total_seconds())
    if seconds < 60:
        return "just now"
    for unit, size in (("d", 86400), ("h", 3600), ("m", 60)):
        if seconds >= size:
            n = seconds // size
            return f"{n}{unit} ago" if unit != "d" or n < 30 else dt.strftime("%d %b %Y")
    return dt.strftime("%d %b %Y")


def short_dt(value: str | None) -> str:
    dt = parse_dt(value)
    return dt.astimezone().strftime("%d %b %Y, %H:%M") if dt else "—"


def human_bytes(n: int | None) -> str:
    if n is None:
        return "—"
    size = float(n)
    for unit in ("B", "KB", "MB", "GB"):
        if size < 1024 or unit == "GB":
            return f"{size:.0f} {unit}" if unit == "B" else f"{size:.1f} {unit}"
        size /= 1024
    return f"{size:.1f} GB"


def compact_number(n: int | float | None) -> str:
    if n is None:
        return "—"
    n = float(n)
    for suffix, size in (("B", 1e9), ("M", 1e6), ("k", 1e3)):
        if abs(n) >= size:
            return f"{n / size:.1f}{suffix}".replace(".0", "")
    return f"{n:.0f}"
