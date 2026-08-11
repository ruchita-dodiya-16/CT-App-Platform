"""Lightweight API smoke tests (no third-party mocks)."""


def test_health_ok(client):
    r = client.get("/health")
    assert r.status_code == 200
    body = r.json()
    assert body.get("ok") is True
    assert body.get("status") == "running"
