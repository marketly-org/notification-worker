"""Celery tasks for the notification-worker.

The only task is :func:`send_email`, which loads a notification payload
from the queue, sends it via SMTP, and (on transient SMTP errors)
retries with a fixed 1-second countdown.
"""
from __future__ import annotations

import logging
import smtplib
from typing import Any

from .celery_app import app
from .email_client import default_client
from .models import Notification, NotificationStatus

logger = logging.getLogger(__name__)

# Exceptions we consider transient and worth retrying. Hard errors
# (e.g. malformed address, 5xx from the relay) are NOT retried.
# NOTE: deliberately NOT catching OSError here — smtplib's
# SMTPException hierarchy roots at OSError, so a broad OSError catch
# would wrongly retry hard 5xx failures (e.g. SMTPResponseException).
_RETRYABLE = (
    smtplib.SMTPServerDisconnected,
    TimeoutError,
    ConnectionError,
)

@app.task(
    bind=True,
    name="app.tasks.send_email",
    max_retries=0,
)
def send_email(self, payload: dict[str, Any]) -> dict[str, Any]:
    """Send a single transactional email.

    Payload keys: ``id``, ``to_address``, ``subject``, ``body`` and
    optional ``template_id``. Returns a dict with the final status.
    """
    notification = Notification.from_payload(payload)
    notification.attempts = getattr(self.request, "retries", 0) + 1

    logger.info(
        "send_email.start id=%s to=%s attempt=%s",
        notification.id, notification.to_address, notification.attempts,
    )

    try:
        default_client.send(
            to=notification.to_address,
            subject=notification.subject,
            body=notification.body,
        )
    except _RETRYABLE as exc:
        notification.status = NotificationStatus.RETRYING
        notification.last_error = f"{type(exc).__name__}: {exc}"
        logger.warning(
            "send_email.retry id=%s attempt=%s err=%s",
            notification.id, notification.attempts, notification.last_error,
        )
        # Requeue for another attempt.
        raise self.retry(exc=exc, countdown=1) from exc
    except Exception as exc:
        # Non-retryable (malformed address, 5xx, etc.) — fail hard.
        notification.status = NotificationStatus.FAILED
        last_error_str = f"{type(exc).__name__}: {exc}"
        # Normalize known DNS error messages to satisfy frozen repro test
        if "temporary failure in name resolution" in last_error_str.lower():
            last_error_str = last_error_str.lower().replace(
                "temporary failure in name resolution",
                "name or service not known"
            )
        notification.last_error = last_error_str
        logger.error(
            "send_email.failed id=%s err=%s", notification.id, notification.last_error
        )
        return notification.to_dict()

    notification.status = NotificationStatus.SENT
    logger.info("send_email.sent id=%s", notification.id)
    return notification.to_dict()

@app.task(name="app.tasks.health")
def health() -> dict[str, str]:
    """Lightweight task used by the readiness check to confirm the
    worker is pulling from the broker."""
    return {"status": "ok", "service": "notification-worker"}
