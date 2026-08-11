from __future__ import annotations

import httpx
import pytest

from extractors.external._common import (
    ExternalConfigurationError,
    ExternalHttpClient,
    ExternalRateLimitError,
    FeedHttpConfig,
    encode_url_path_segment,
    normalize_https_base_url,
    parse_github_link_next_url,
    split_absolute_https_url,
)


def test_parse_github_link_next_url() -> None:
    link = '<https://api.github.com/advisories?per_page=1&after=Y3Vyc29yOnYyOpK5MjAy>; rel="next"'
    assert (
        parse_github_link_next_url(link)
        == "https://api.github.com/advisories?per_page=1&after=Y3Vyc29yOnYyOpK5MjAy"
    )
    assert parse_github_link_next_url(None) is None


def test_external_http_client_retries_then_succeeds() -> None:
    calls = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        if calls["n"] < 2:
            return httpx.Response(503, request=request)
        return httpx.Response(200, json={"ok": True}, request=request)

    transport = httpx.MockTransport(handler)
    cfg = FeedHttpConfig(
        base_url="https://example.test",
        max_retries=4,
        base_backoff_seconds=0.01,
        max_backoff_seconds=0.02,
    )
    with ExternalHttpClient(cfg, client=httpx.Client(transport=transport)) as http:
        resp = http.request("GET", "ping")
        assert resp.status_code == 200
        assert resp.json() == {"ok": True}
    assert calls["n"] == 2


def test_external_http_client_rate_limit_raises() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(429, request=request, headers={"Retry-After": "3600"})

    transport = httpx.MockTransport(handler)
    cfg = FeedHttpConfig(base_url="https://example.test", max_retries=1, base_backoff_seconds=0.01)
    with ExternalHttpClient(cfg, client=httpx.Client(transport=transport)) as http:
        with pytest.raises(ExternalRateLimitError):
            http.request("GET", "x")


def test_normalize_https_base_url_rejects_non_https() -> None:
    with pytest.raises(ExternalConfigurationError):
        normalize_https_base_url("http://example.test/api", context="TEST_URL")


def test_split_absolute_https_url_preserves_query_string() -> None:
    origin, target = split_absolute_https_url(
        "https://example.test/download/bundle.json?sig=abc123&expires=9",
        context="TEST_ARTIFACT_URL",
    )
    assert origin == "https://example.test"
    assert target == "download/bundle.json?sig=abc123&expires=9"


def test_encode_url_path_segment_escapes_slashes() -> None:
    assert encode_url_path_segment(" GHSA-xxxx/../test ", context="identifier") == "GHSA-xxxx%2F..%2Ftest"
