"""MinIO cache for external feeds (ADR-012)."""

from __future__ import annotations

import hashlib
import io
import json
from datetime import UTC, datetime

from minio import Minio

from extractors._framework.config import get_settings


def _client() -> Minio:
    s = get_settings()
    return Minio(
        s.MINIO_ENDPOINT,
        access_key=s.MINIO_ACCESS_KEY,
        secret_key=s.MINIO_SECRET_KEY,
        secure=False,
    )


def _ensure_bucket(client: Minio, bucket: str) -> None:
    if not client.bucket_exists(bucket):
        client.make_bucket(bucket)


def cache_payload(*, feed: str, payload: bytes | str | dict | list) -> str:
    """Write payload to brain-cache bucket. Returns object key."""
    client = _client()
    _ensure_bucket(client, "brain-cache")
    if isinstance(payload, (dict, list)):
        body = json.dumps(payload, default=str).encode("utf-8")
    elif isinstance(payload, str):
        body = payload.encode("utf-8")
    else:
        body = payload
    digest = hashlib.sha256(body).hexdigest()
    today = datetime.now(UTC).strftime("%Y/%m/%d")
    key = f"{feed}/{today}/{digest}.json"
    client.put_object(
        "brain-cache",
        key,
        data=io.BytesIO(body),
        length=len(body),
        content_type="application/json",
    )
    return key


def read_latest_cached(*, feed: str) -> bytes | None:
    """Read the most recent cached blob; returns None if none."""
    client = _client()
    if not client.bucket_exists("brain-cache"):
        return None
    objs = sorted(
        (
            o
            for o in client.list_objects(
                "brain-cache", prefix=f"{feed}/", recursive=True
            )
        ),
        key=lambda o: o.last_modified or datetime.min.replace(tzinfo=UTC),
        reverse=True,
    )
    if not objs:
        return None
    obj = client.get_object("brain-cache", objs[0].object_name)
    try:
        return obj.read()
    finally:
        obj.close()
        obj.release_conn()
