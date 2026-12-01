"""HTTP client for the KnowSphere API.

Tokens live in Streamlit session state (server-side, per browser session).
Expired access tokens are refreshed transparently once per request.
"""
from __future__ import annotations

import json
import os
from collections.abc import Iterator
from typing import Any

import requests
import streamlit as st

def _api_url() -> str:
    """Environment variable first, then Streamlit secrets (Streamlit Community Cloud)."""
    url = os.environ.get("KNOWSPHERE_API_URL")
    if not url:
        try:
            url = st.secrets.get("KNOWSPHERE_API_URL")
        except Exception:  # no secrets file configured
            url = None
    return (url or "http://127.0.0.1:8000").rstrip("/")


API_URL = _api_url()
API = f"{API_URL}/api/v1"
TIMEOUT = (5, 120)


class ApiError(Exception):
    def __init__(self, status: int, message: str, code: str = "error", details: dict | None = None):
        super().__init__(message)
        self.status, self.message, self.code, self.details = status, message, code, details or {}


class SessionExpired(ApiError):
    pass


def _parse_error(resp: requests.Response) -> ApiError:
    try:
        err = resp.json().get("error", {})
        message = err.get("message") or resp.reason
        details = err.get("details") or {}
        if err.get("code") == "validation_error" and details.get("errors"):
            message = "; ".join(e["msg"].removeprefix("Value error, ") for e in details["errors"])
        return ApiError(resp.status_code, message, err.get("code", "error"), details)
    except ValueError:
        return ApiError(resp.status_code, resp.reason or "Request failed")


def store_session(data: dict) -> None:
    st.session_state["auth"] = data


def clear_session() -> None:
    for key in list(st.session_state.keys()):
        del st.session_state[key]


def _headers() -> dict:
    auth = st.session_state.get("auth")
    return {"Authorization": f"Bearer {auth['access_token']}"} if auth else {}


def _refresh() -> bool:
    auth = st.session_state.get("auth")
    if not auth:
        return False
    try:
        resp = requests.post(f"{API}/auth/refresh", json={"refresh_token": auth["refresh_token"]}, timeout=TIMEOUT)
    except requests.RequestException:
        return False
    if resp.status_code != 200:
        return False
    store_session(resp.json())
    return True


def request(method: str, path: str, *, auth: bool = True, **kwargs) -> Any:
    url = f"{API}{path}"
    for attempt in range(2):
        headers = {**kwargs.pop("headers", {}), **(_headers() if auth else {})}
        try:
            resp = requests.request(method, url, headers=headers, timeout=TIMEOUT, **kwargs)
        except requests.ConnectionError as exc:
            raise ApiError(0, f"Cannot reach the KnowSphere API at {API_URL}. Is the backend running?") from exc
        except requests.Timeout as exc:
            raise ApiError(0, "The request timed out. Please try again.") from exc
        if resp.status_code == 401 and auth and attempt == 0 and _refresh():
            continue
        if resp.status_code == 401 and auth:
            clear_session()
            raise SessionExpired(401, "Your session has expired. Please sign in again.")
        if resp.status_code >= 400:
            raise _parse_error(resp)
        if resp.status_code == 204 or not resp.content:
            return None
        if "application/json" in resp.headers.get("content-type", ""):
            return resp.json()
        return resp.content
    raise ApiError(401, "Authentication failed.")


def get(path: str, **kw):
    return request("GET", path, **kw)


def post(path: str, **kw):
    return request("POST", path, **kw)


def patch(path: str, **kw):
    return request("PATCH", path, **kw)


def put(path: str, **kw):
    return request("PUT", path, **kw)


def delete(path: str, **kw):
    return request("DELETE", path, **kw)


def stream_answer(conversation_id: str, question: str) -> Iterator[dict]:
    """Yield NDJSON events from the streaming chat endpoint."""
    url = f"{API}/chat/conversations/{conversation_id}/messages"
    for attempt in range(2):
        try:
            resp = requests.post(url, params={"stream": "true"}, json={"question": question},
                                 headers=_headers(), stream=True, timeout=(5, 300))
        except requests.RequestException as exc:
            raise ApiError(0, f"Cannot reach the KnowSphere API at {API_URL}.") from exc
        if resp.status_code == 401 and attempt == 0 and _refresh():
            continue
        if resp.status_code >= 400:
            raise _parse_error(resp)
        with resp:
            for line in resp.iter_lines(decode_unicode=True):
                if line:
                    yield json.loads(line)
        return


def public_config() -> dict:
    """Sign-in page settings; falls back to permissive defaults if unavailable."""
    try:
        return requests.get(f"{API}/system/public-config", timeout=3).json()
    except Exception:
        return {"allow_public_registration": True, "public_demo_notice": None}


def backend_health(timeout: float = 3) -> dict | None:
    try:
        return requests.get(f"{API_URL}/health", timeout=timeout).json()
    except Exception:
        return None


def wait_for_backend(max_seconds: float = 90) -> dict | None:
    """Free hosting tiers sleep when idle; the first request wakes the server up."""
    import time

    deadline = time.monotonic() + max_seconds
    while time.monotonic() < deadline:
        health = backend_health(timeout=min(30, max(3, deadline - time.monotonic())))
        if health is not None:
            return health
        time.sleep(3)
    return None
