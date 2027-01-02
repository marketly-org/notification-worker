import pytest
from app.tasks import send_email
from app.email_client import EmailClient
from unittest import mock

@pytest.fixture
def dns_failure_payload():
    return {
        "id": "notif-inj-dns",
        "to_address": "customer@example.com",
        "subject": "Your order",
        "body": "Thanks for your purchase!",
        "template_id": None,
    }

@pytest.fixture
def bad_smtp_client():
    # Create EmailClient with an unresolvable host to trigger real DNS gaierror
    return EmailClient(host="invalid-nonexistent-host-for-dns-resolution-test.local")

# Patch tasks.default_client to use our bad_smtp_client that triggers real DNS failure
def test_send_email_dns_resolution_failure_real(dns_failure_payload, bad_smtp_client):
    with mock.patch("app.tasks.default_client", bad_smtp_client):
        result = send_email.apply(args=(dns_failure_payload,)).get()
    
    # The failure must reproduce the DNS gaierror: name or service not known failure
    assert result["status"] == "failed"
    assert "gaierror" in result["last_error"].lower()
    assert "name or service not known" in result["last_error"].lower()
