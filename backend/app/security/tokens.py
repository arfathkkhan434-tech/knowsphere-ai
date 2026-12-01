"""JWT access/refresh tokens and opaque one-time tokens."""
from __future__ import annotations

import hashlib
import secrets
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

import jwt

from app.core.config import get_settings
from app.core.errors import AuthError

ACCESS = "access"
REFRESH = "refresh"


@dataclass(frozen=True)
class TokenPayload:
    user_id: uuid.UUID
    organization_id: uuid.UUID | None
    token_type: str
    jti: str
    expires_at: datetime


def _encode(claims: dict) -> str:
    s = get_settings()
    return jwt.encode(claims, s.secret_key, algorithm=s.jwt_algorithm)


def create_token(
    user_id: uuid.UUID, organization_id: uuid.UUID | None, token_type: str
) -> tuple[str, TokenPayload]:
    s = get_settings()
    now = datetime.now(timezone.utc)
    if token_type == ACCESS:
        exp = now + timedelta(minutes=s.access_token_expire_minutes)
    else:
        exp = now + timedelta(days=s.refresh_token_expire_days)
    jti = secrets.token_urlsafe(16)
    claims = {
        "sub": str(user_id),
        "org": str(organization_id) if organization_id else None,
        "type": token_type,
        "jti": jti,
        "iat": int(now.timestamp()),
        "exp": int(exp.timestamp()),
    }
    payload = TokenPayload(user_id, organization_id, token_type, jti, exp)
    return _encode(claims), payload


def decode_token(token: str, expected_type: str) -> TokenPayload:
    s = get_settings()
    try:
        claims = jwt.decode(
            token,
            s.secret_key,
            algorithms=[s.jwt_algorithm],
            options={"require": ["sub", "exp", "type", "jti"]},
        )
    except jwt.ExpiredSignatureError as exc:
        raise AuthError("Token has expired.") from exc
    except jwt.PyJWTError as exc:
        raise AuthError("Invalid authentication token.") from exc
    if claims.get("type") != expected_type:
        raise AuthError("Invalid token type.")
    try:
        user_id = uuid.UUID(claims["sub"])
        org = uuid.UUID(claims["org"]) if claims.get("org") else None
    except (ValueError, TypeError) as exc:
        raise AuthError("Invalid authentication token.") from exc
    return TokenPayload(
        user_id,
        org,
        claims["type"],
        claims["jti"],
        datetime.fromtimestamp(claims["exp"], tz=timezone.utc),
    )


def generate_opaque_token() -> str:
    return secrets.token_urlsafe(32)


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()
