import time
from unittest.mock import patch

import pytest

from app.utils.crypto import sign_payload, verify_signature


class TestSignPayload:
    """Unit tests for sign_payload()."""

    def test_returns_tuple_of_header_and_timestamp(self):
        """sign_payload returns a (header_string, timestamp_int) tuple."""
        header, timestamp = sign_payload('{"key": "value"}', "whsec_test123")

        assert isinstance(header, str)
        assert isinstance(timestamp, int)
        assert header.startswith("t=")
        assert ",v1=" in header

    def test_header_contains_timestamp_and_hex_digest(self):
        """The signature header format is t={ts},v1={hex_digest}."""
        header, timestamp = sign_payload("test-body", "secret")

        expected_prefix = f"t={timestamp},v1="
        assert header.startswith(expected_prefix)
        # v1 should be a 64-char hex string (SHA-256)
        hex_part = header.split("v1=")[1]
        assert len(hex_part) == 64
        int(hex_part, 16)  # should not raise

    def test_different_timestamps_produce_different_signatures(self):
        """Different timestamps produce different HMAC digests."""
        body = "same-body"
        secret = "secret-key"

        header1, ts1 = sign_payload(body, secret, timestamp=1000)
        header2, ts2 = sign_payload(body, secret, timestamp=2000)

        assert ts1 != ts2
        assert header1 != header2

    def test_same_inputs_produce_same_signature(self):
        """Same body, secret, and timestamp produce identical signatures."""
        body = "deterministic-body"
        secret = "deterministic-secret"
        ts = 1715767500

        header1, _ = sign_payload(body, secret, timestamp=ts)
        header2, _ = sign_payload(body, secret, timestamp=ts)

        assert header1 == header2

    def test_default_timestamp_is_current_time(self):
        """When no timestamp is given, it defaults to current Unix time."""
        before = int(time.time())
        header, timestamp = sign_payload("body", "secret")
        after = int(time.time())

        assert before <= timestamp <= after
        assert f"t={timestamp}," in header


class TestVerifySignature:
    """Unit tests for verify_signature()."""

    def test_valid_signature_returns_true(self):
        """A correctly signed payload verifies successfully."""
        body = b'{"order_id": 1042}'
        secret = "whsec_test_key"
        header, ts = sign_payload(body.decode("utf-8"), secret)

        assert verify_signature(body, header, secret) is True

    def test_tampered_payload_returns_false(self):
        """Changing the body after signing causes verification to fail."""
        original_body = b'{"amount": 100}'
        tampered_body = b'{"amount": 999}'
        secret = "whsec_test_key"
        header, ts = sign_payload(original_body.decode("utf-8"), secret)

        assert verify_signature(tampered_body, header, secret) is False

    def test_wrong_secret_key_returns_false(self):
        """Using a different secret key causes verification to fail."""
        body = b'{"order_id": 1042}'
        header, ts = sign_payload(body.decode("utf-8"), "correct-secret")

        assert verify_signature(body, header, "wrong-secret") is False

    def test_malformed_header_returns_false(self):
        """Malformed signature headers are rejected."""
        body = b'{"order_id": 1042}'
        secret = "whsec_test_key"

        # Missing v1
        assert verify_signature(body, "t=12345", secret) is False
        # Missing t
        assert verify_signature(body, "v1=abc", secret) is False
        # Empty header
        assert verify_signature(body, "", secret) is False
        # Garbage header
        assert verify_signature(body, "not-a-valid-header", secret) is False
        # Non-integer timestamp
        assert verify_signature(body, "t=notanumber,v1=abc", secret) is False

    def test_expired_timestamp_returns_false(self):
        """Timestamps older than tolerance_seconds are rejected."""
        body = b'{"order_id": 1042}'
        secret = "whsec_test_key"
        old_timestamp = int(time.time()) - 600  # 10 minutes ago
        header, _ = sign_payload(body.decode("utf-8"), secret, timestamp=old_timestamp)

        assert verify_signature(body, header, secret, tolerance_seconds=300) is False

    def test_timestamp_within_tolerance_returns_true(self):
        """Timestamps within tolerance_seconds are accepted."""
        body = b'{"order_id": 1042}'
        secret = "whsec_test_key"
        recent_timestamp = int(time.time()) - 100  # 100 seconds ago
        header, _ = sign_payload(body.decode("utf-8"), secret, timestamp=recent_timestamp)

        assert verify_signature(body, header, secret, tolerance_seconds=300) is True

    def test_custom_tolerance_seconds(self):
        """Custom tolerance window is respected."""
        body = b'{"order_id": 1042}'
        secret = "whsec_test_key"
        # 200 seconds ago — within 300 but outside 60
        oldish_timestamp = int(time.time()) - 200
        header, _ = sign_payload(body.decode("utf-8"), secret, timestamp=oldish_timestamp)

        assert verify_signature(body, header, secret, tolerance_seconds=60) is False
        assert verify_signature(body, header, secret, tolerance_seconds=300) is True