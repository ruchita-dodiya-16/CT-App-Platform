from __future__ import annotations

import hashlib
import hmac
import time


def build_brain_signature(
    *,
    producer: str,
    content_sha256: str,
    timestamp: int,
    shared_secret: str,
    access_context: str = "",
) -> str:
    signature_payload = (
        f"{timestamp}.{producer}.{content_sha256}.{access_context}"
        if access_context
        else f"{timestamp}.{producer}.{content_sha256}"
    )
    payload = signature_payload.encode("utf-8")
    return hmac.new(shared_secret.encode("utf-8"), payload, hashlib.sha256).hexdigest()


def build_signed_headers(
    *,
    producer: str,
    body: bytes,
    shared_secret: str,
    access_context: str = "",
) -> dict[str, str]:
    timestamp = int(time.time())
    content_sha256 = hashlib.sha256(body).hexdigest()
    signature = build_brain_signature(
        producer=producer,
        content_sha256=content_sha256,
        timestamp=timestamp,
        shared_secret=shared_secret,
        access_context=access_context,
    )
    headers = {
        "Content-Type": "application/json",
        "X-Brain-Producer": producer,
        "X-Brain-Timestamp": str(timestamp),
        "X-Brain-Content-SHA256": content_sha256,
        "X-Brain-Signature": signature,
    }
    if access_context:
        headers["X-Brain-Access-Context"] = access_context
    return headers
