import pytest
from unittest.mock import patch
from app.tasks import send_email
import socket

# This test simulates DNS resolution failure causing send_email to fail with gaierror

@patch("socket.getaddrinfo")
def test_send_email_dns_failure(mock_getaddrinfo):
    # Simulate DNS resolution failure by raising socket.gaierror
    mock_getaddrinfo.side_effect = socket.gaierror(-2, "Name or service not known")

    result = send_email(
        id="test-id",
        to_address="customer@example.com",
        subject="Test Subject",
        body="Test Body",
        template_id=None,
        attempt=1,
    )
    assert result["status"] == "failed"
    assert "Name or service not known" in result["last_error"]
