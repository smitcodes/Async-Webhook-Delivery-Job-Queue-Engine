import hashlib
import hmac
import time
from typing import Optional


def sign_payload(
    raw_body: str,
    secret_key: str,
    timestamp: Optional[int] = None,
) -> tuple[str, int]:
    """Compute an HMAC-SHA256 signature for the payload.

    Args:
        raw_body: The raw body string to sign.
        secret_key: The shared secret key (UTF-8).
        timestamp: Optional Unix timestamp. Defaults to current time.

    Returns:
        A tuple of (signature_header, timestamp) where signature_header is
        formatted as "t={timestamp},v1={hex_digest}".
    """
    if timestamp is None:
        timestamp = int(time.time())

    signed_payload = f"{timestamp}.{raw_body}".encode("utf-8")
    hex_digest = hmac.new(
        key=secret_key.encode("utf-8"),
        msg=signed_payload,
        digestmod=hashlib.sha256,
    ).hexdigest()

    signature_header = f"t={timestamp},v1={hex_digest}"
    return signature_header, timestamp


def verify_signature(
    raw_body: bytes,
    signature_header: str,
    secret_key: str,
    tolerance_seconds: int = 300,
) -> bool:
    """Verify an HMAC-SHA256 signature header.

    Args:
        raw_body: The raw body bytes received.
        signature_header: The signature header in format "t={ts},v1={hex}".
        secret_key: The shared secret key (UTF-8).
        tolerance_seconds: Maximum allowed timestamp drift in seconds.

    Returns:
        True if the signature is valid and within the replay window, False otherwise.
    """
    try:
        parts = dict(item.split("=", 1) for item in signature_header.split(","))
        timestamp = int(parts["t"])
        received_hash = parts["v1"]
    except (ValueError, KeyError):
        return False

    # Reject timestamps outside the replay window
    if abs(time.time() - timestamp) > tolerance_seconds:
        return False

    # Recompute expected signature over f"{timestamp}.{raw_body}"
    signed_payload = f"{timestamp}.".encode("utf-8") + raw_body
    expected_hash = hmac.new(
        key=secret_key.encode("utf-8"),
        msg=signed_payload,
        digestmod=hashlib.sha256,
    ).hexdigest()

    # Constant-time comparison to guard against timing attacks
    return hmac.compare_digest(expected_hash, received_hash)