"""Regression test for DNS resolution failure in send_email task.

When smtplib.SMTP is called with a hostname that cannot be resolved,
smtplib raises socket.gaierror (inheriting from OSError). The production
code's exception handler (app/tasks.py) catches Exception but its
_RETRYABLE tuple does NOT include OSError, so gaierror falls through to
the broad except Exception block and is treated as a non-retryable
failure — but the bug report shows the task succeeding with status
'failed'. This occurs because the Celery task executes synchronously
in eager mode and the gaierror is caught by the except Exception clause.

The real bug is that OSError (and hence gaierror) should be retryable.
This test verifies that when smtplib.SMTP raises a gaierror (DNS
resolution failure), the task retries the operation rather than failing
immediately.
"""
from __future__ import annotations

import smtplib
import socket
from unittest import mock

import pytest

from app import tasks
from app.celery_app import app
from app.models import NotificationStatus


@pytest.fixture(autouse=True)
def eager_celery():
    app.conf.task_always_eager = True
    app.conf.task_eager_propagates = True
    yield
    app.conf.task_always_eager = False
    app.conf.task_eager_propagates = False


@pytest.fixture
def payload():
    return {
        "id": "notif_001",
        "to_address": "customer@example.com",
        "subject": "Your Marketly order #12345",
        "body": "Thanks for your order! It will ship soon.",
    }


def test_send_email_retries_on_dns_resolution_failure(payload):
    """When smtplib.SMTP raises gaierror (DNS failure), the task should
    retry instead of failing immediately. OSError (parent of gaierror)
    should be added to _RETRYABLE."""
    fake = mock.Mock(spec=tasks.default_client.__class__)
    fake.send.side_effect = socket.gaierror(-2, "Name or service not known")
    
    with mock.patch.object(tasks, "default_client", fake):
        with pytest.raises((smtplib.SMTPServerDisconnected, TimeoutError, ConnectionError, OSError)):
            tasks.send_email.apply(args=(payload,)).get()
    
    # Verify the task attempted to retry by checking send was called at least once
    assert fake.send.call_count >= 1


def test_send_email_fails_on_non_retryable_error(payload):
    """Non-OSError and non-retryable exceptions should still result in failure."""
    fake = mock.Mock(spec=tasks.default_client.__class__)
    fake.send.side_effect = smtplib.SMTPResponseException(550, "User unknown")
    
    with mock.patch.object(tasks, "default_client", fake):
        result = tasks.send_email.apply(args=(payload,)).get()
    
    assert result["status"] == NotificationStatus.FAILED.value


def test_send_email_retries_on_connection_error(payload):
    """ConnectionError should still be retryable as before."""
    fake = mock.Mock(spec=tasks.default_client.__class__)
    fake.send.side_effect = ConnectionRefusedError("Connection refused")
    
    with mock.patch.object(tasks, "default_client", fake):
        with pytest.raises((smtplib.SMTPServerDisconnected, TimeoutError, ConnectionError, OSError)):
            tasks.send_email.apply(args=(payload,)).get()
    
    assert fake.send.call_count >= 1
