"""
FastAPI ObservabilityMiddleware (pure ASGI).

- Reads or generates ``X-Request-ID``
- Reads ``X-Session-ID`` from the frontend (browser-session scoped)
- Extracts ``user_id``, ``user_email``, and ``org_id`` from JWT
- Extracts W3C ``traceparent`` and starts a server OTEL span
- Sets all context vars for downstream logging, tracing, Sentry, PostHog
- Adds ``X-Request-ID`` and ``X-Trace-ID`` to response headers
- Sets Sentry scope (user + ct.* tags) on every request

Uses raw ASGI interface instead of ``BaseHTTPMiddleware`` to avoid buffering
the entire response body in memory — critical for streaming responses and
high-concurrency under load.
"""

from __future__ import annotations

from opentelemetry import trace
from opentelemetry.propagate import extract
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from observability.context import generate_request_id, set_context


class ObservabilityMiddleware:
    """Pure ASGI middleware — zero-copy streaming, no body buffering."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] not in ("http", "websocket"):
            await self.app(scope, receive, send)
            return

        headers = dict(scope.get("headers") or [])
        request_id = headers.get(b"x-request-id", b"").decode("latin-1") or generate_request_id()
        session_id = headers.get(b"x-session-id", b"").decode("latin-1") or None

        user_id, user_email, org_id = _extract_jwt_claims(headers)

        # Extract W3C traceparent/tracestate so this span becomes a child of
        # the browser Sentry transaction when the header is present.
        carrier = {k.decode("latin-1"): v.decode("latin-1") for k, v in headers.items()}
        parent_ctx = extract(carrier)

        method = scope.get("method", "")
        path = scope.get("path", "")
        span_name = f"{method} {path}" if method else path

        tracer = trace.get_tracer("ct.api")
        with tracer.start_as_current_span(span_name, context=parent_ctx) as span:
            span_ctx = span.get_span_context()
            trace_id: str | None = None
            if span_ctx and span_ctx.is_valid:
                trace_id = format(span_ctx.trace_id, "032x")

            set_context(
                request_id=request_id,
                session_id=session_id,
                user_id=user_id,
                user_email=user_email,
                org_id=org_id,
            )

            _apply_span_attrs(span, request_id, session_id, user_id, org_id)
            _apply_sentry_scope(
                request_id=request_id,
                session_id=session_id,
                user_id=user_id,
                user_email=user_email,
                org_id=org_id,
                trace_id=trace_id,
            )

            async def send_with_ids(message: Message) -> None:
                if message["type"] == "http.response.start":
                    resp_headers = list(message.get("headers") or [])
                    resp_headers.append((b"x-request-id", request_id.encode("latin-1")))
                    if trace_id:
                        resp_headers.append((b"x-trace-id", trace_id.encode("latin-1")))
                    message["headers"] = resp_headers
                await send(message)

            await self.app(scope, receive, send_with_ids)


def _apply_span_attrs(
    span: trace.Span,
    request_id: str,
    session_id: str | None,
    user_id: str | None,
    org_id: str | None,
) -> None:
    """Attach ct.* business identifiers as span attributes."""
    span.set_attribute("ct.request_id", request_id)
    if session_id:
        span.set_attribute("ct.session_id", session_id)
    if user_id:
        span.set_attribute("user.id", user_id)
    if org_id:
        span.set_attribute("ct.org_id", org_id)


def _apply_sentry_scope(
    *,
    request_id: str,
    session_id: str | None,
    user_id: str | None,
    user_email: str | None,
    org_id: str | None,
    trace_id: str | None,
) -> None:
    """
    Set Sentry scope tags + user for this request so errors always carry
    correlation identifiers without extra call sites.
    """
    try:
        import sentry_sdk
    except ImportError:
        return

    sentry_scope = sentry_sdk.get_current_scope()
    sentry_scope.set_tag("ct.request_id", request_id)
    if session_id:
        sentry_scope.set_tag("ct.session_id", session_id)
    if org_id:
        sentry_scope.set_tag("ct.org_id", org_id)
    if trace_id:
        sentry_scope.set_tag("ct.trace_id", trace_id)
    if user_id or user_email:
        sentry_scope.set_user({"id": user_id, "email": user_email})


def _extract_jwt_claims(
    raw_headers: dict[bytes, bytes],
) -> tuple[str | None, str | None, str | None]:
    """
    Single JWT decode to extract user_id, user_email, and org_id.
    Best-effort, non-blocking — returns (None, None, None) on any failure.
    Intentionally skips signature verification (tagging only — the verified
    decode happens in get_current_user dependency).
    """
    auth = raw_headers.get(b"authorization", b"").decode("latin-1")
    if not auth.startswith("Bearer "):
        return None, None, None
    try:
        import jwt

        token = auth[7:]  # skip "Bearer "
        payload = jwt.decode(token, options={"verify_signature": False})
        uid = payload.get("user_id") or payload.get("sub")
        email = payload.get("email")
        oid = payload.get("org_id") or payload.get("organization_id")
        return (
            str(uid) if uid else None,
            str(email) if email else None,
            str(oid) if oid else None,
        )
    except Exception:
        return None, None, None
