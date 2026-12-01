"""Reusable UI building blocks (cards, badges, headers, empty states, API guards)."""
from __future__ import annotations

import html
import re
from collections.abc import Callable
from typing import Any

import streamlit as st

from services.api_client import ApiError, SessionExpired

_MD_HEADING = re.compile(r"^\s{0,3}#{1,6}\s+", re.M)
_MD_QUOTE = re.compile(r"^\s{0,3}>\s?", re.M)
_MD_EMPHASIS = re.compile(r"(\*\*|__|`)")


def esc(value: Any) -> str:
    return html.escape("" if value is None else str(value))


def plain_text(markdown_text: str) -> str:
    """Strip common Markdown markers from a retrieved passage for clean display."""
    text = _MD_HEADING.sub("", markdown_text)
    text = _MD_QUOTE.sub("", text)
    return _MD_EMPHASIS.sub("", text)


def page_header(title: str, subtitle: str = "", eyebrow: str = "") -> None:
    st.markdown(
        f"""<div class="ks-page-header">
              {f'<div class="ks-eyebrow">{esc(eyebrow)}</div>' if eyebrow else ''}
              <h1>{esc(title)}</h1>
              {f'<p>{esc(subtitle)}</p>' if subtitle else ''}
            </div>""",
        unsafe_allow_html=True,
    )


def metric_card(label: str, value: Any, hint: str = "", icon: str = "") -> None:
    st.markdown(
        f"""<div class="ks-card ks-metric">
              <div class="ks-metric-label">{f'<span class="ks-icon-dot">{icon}</span>' if icon else ''}{esc(label)}</div>
              <div class="ks-metric-value">{esc(value)}</div>
              <div class="ks-metric-hint">{esc(hint)}</div>
            </div>""",
        unsafe_allow_html=True,
    )


def metric_row(items: list[tuple]) -> None:
    cols = st.columns(len(items))
    for col, item in zip(cols, items):
        with col:
            metric_card(*item)


def status_badge(status: str) -> str:
    labels = {"indexed": "Indexed", "processing": "Processing", "uploaded": "Uploaded", "failed": "Failed"}
    return f'<span class="ks-badge {esc(status)}">{labels.get(status, esc(status))}</span>'


def badge(text: str, kind: str = "plain") -> str:
    return f'<span class="ks-badge {kind}">{esc(text)}</span>'


def empty_state(title: str, body: str = "", icon: str = "📭") -> None:
    st.markdown(
        f"""<div class="ks-empty">
              <div class="ks-empty-icon">{icon}</div>
              <div class="ks-empty-title">{esc(title)}</div>
              <div class="ks-empty-body">{esc(body)}</div>
            </div>""",
        unsafe_allow_html=True,
    )


def score_bar(score: float) -> str:
    pct = max(0, min(100, int(round(score * 100))))
    return (f'<span class="ks-score"><span class="ks-score-bar"><span style="width:{pct}%"></span></span>'
            f'{score:.2f}</span>')


def source_card(title: str, snippet: str, *, page: int | None = None, score: float | None = None,
                rank: int | None = None, max_chars: int = 700) -> None:
    text = plain_text(snippet).strip()
    if len(text) > max_chars:
        text = text[:max_chars].rsplit(" ", 1)[0] + "…"
    meta = []
    if page:
        meta.append(f"Page {page}")
    if score is not None:
        meta.append(f"Relevance {score_bar(score)}")
    head = f"[{rank}] " if rank else ""
    st.markdown(
        f"""<div class="ks-source">
              <div class="ks-source-head">
                <div class="ks-source-title">{esc(head)}{esc(title)}</div>
                <div class="ks-source-meta">{' · '.join(meta)}</div>
              </div>
              <div class="ks-source-snippet">{esc(text)}</div>
            </div>""",
        unsafe_allow_html=True,
    )


def status_rows(rows: list[tuple[str, str, str]]) -> None:
    """rows: (label, value, level) where level in ok|warn|bad|''"""
    body = "".join(
        f'<div class="ks-status-row"><span>{esc(label)}</span>'
        f'<span class="{f"ks-{level}" if level else ""}">{esc(value)}</span></div>'
        for label, value, level in rows
    )
    st.markdown(f'<div class="ks-card">{body}</div>', unsafe_allow_html=True)


def call(fn: Callable, *args, error_prefix: str = "", quiet: bool = False, **kwargs) -> Any:
    """Run an API call; show a friendly error instead of a stack trace."""
    try:
        return fn(*args, **kwargs)
    except SessionExpired:
        st.warning("Your session has expired. Please sign in again.")
        st.rerun()
    except ApiError as exc:
        if not quiet:
            st.error(f"{error_prefix}{exc.message}", icon="⚠️")
        return None
