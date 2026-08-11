"""Platform API v2 routes.

These endpoints are user-facing read-side proxies to the Brain service's
``/v2/...`` API. The Brain service owns the data model and business
logic; the platform backend authenticates the browser user, mints a
short-lived brain-api JWT, and forwards the request.

See ``services.brain_bridge.read_proxy`` for the proxy implementation.
"""
