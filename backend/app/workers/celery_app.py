"""Celery application. Start a worker with:

    celery -A app.workers.celery_app worker --loglevel=info --pool=solo   (Windows)
"""
from __future__ import annotations

from celery import Celery

from app.core.config import get_settings
from app.core.logging import configure_logging

_settings = get_settings()
configure_logging(_settings.log_level)

celery_app = Celery(
    "knowsphere",
    broker=_settings.redis_url,
    backend=_settings.redis_url,
    include=["app.workers.tasks"],
)
celery_app.conf.update(
    task_serializer="json",
    accept_content=["json"],
    result_serializer="json",
    task_acks_late=True,
    worker_prefetch_multiplier=1,
    task_time_limit=60 * 30,
    broker_connection_retry_on_startup=True,
)
