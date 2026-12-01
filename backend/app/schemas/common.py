from __future__ import annotations

import re
from typing import Generic, TypeVar

from pydantic import BaseModel, ConfigDict

T = TypeVar("T")


class ORMModel(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class Page(BaseModel, Generic[T]):
    items: list[T]
    total: int


class MessageResponse(BaseModel):
    message: str


def validate_password_strength(value: str) -> str:
    if len(value) < 10:
        raise ValueError("Password must be at least 10 characters long.")
    if len(value) > 128:
        raise ValueError("Password must be at most 128 characters long.")
    checks = [r"[a-z]", r"[A-Z]", r"\d"]
    if not all(re.search(c, value) for c in checks):
        raise ValueError("Password must contain upper-case, lower-case letters and a digit.")
    return value
