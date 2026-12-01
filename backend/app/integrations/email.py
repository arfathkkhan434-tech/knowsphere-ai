"""Outbound email abstraction.

Development uses a console sender that records the event without printing
secrets/tokens. Plug a real SMTP or provider implementation into `get_email_sender`
for production.
"""
from __future__ import annotations

import logging
from typing import Protocol

logger = logging.getLogger("knowsphere.email")


class EmailSender(Protocol):
    def send(self, to: str, subject: str, body: str) -> None: ...


def _mask(email: str) -> str:
    name, _, domain = email.partition("@")
    return f"{name[:2]}***@{domain}"


class ConsoleEmailSender:
    def send(self, to: str, subject: str, body: str) -> None:
        logger.info("Email (not sent - console backend) to=%s subject=%r", _mask(to), subject)


def get_email_sender() -> EmailSender:
    return ConsoleEmailSender()
