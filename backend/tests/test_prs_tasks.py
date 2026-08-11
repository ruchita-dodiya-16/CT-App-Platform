from __future__ import annotations

from types import SimpleNamespace

from tasks import prs_tasks


def _settings(**overrides):
    base = {
        "PRS_PLATFORM_ENABLED": True,
        "PRS_PLATFORM_TASKS_ENABLED": True,
        "PRS_PLATFORM_PR_COMMENT_ENABLED": True,
        "PRS_PLATFORM_BASELINE_SYNC_ENABLED": True,
    }
    base.update(overrides)
    return SimpleNamespace(**base)


class _FakeRedis:
    def __init__(self):
        self.data = {}

    def get(self, key):
        return self.data.get(key)

    def setex(self, key, ttl, value):
        self.data[key] = value


class _NoopLock:
    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False


def test_emit_prs_pr_comment_impl_posts_once(monkeypatch):
    redis_conn = _FakeRedis()
    posted = {}

    async def fake_renderer(**kwargs):
        return SimpleNamespace(body="PRS body")

    def fake_poster(org_id, repo_full_name, pr_number, body, *, label):
        posted.update(
            {
                "org_id": org_id,
                "repo_full_name": repo_full_name,
                "pr_number": pr_number,
                "body": body,
                "label": label,
            }
        )

    monkeypatch.setattr(prs_tasks, "get_settings", lambda: _settings())
    monkeypatch.setattr(prs_tasks, "redis_lock", lambda *args, **kwargs: _NoopLock())

    result = prs_tasks._emit_prs_pr_comment_impl(
        org_id=42,
        project_id=11,
        repo_full_name="octo/repo",
        pr_number=7,
        base_branch="main",
        head_sha="abc1234",
        comment_renderer=fake_renderer,
        comment_poster=fake_poster,
        redis_client=redis_conn,
    )

    assert result["status"] == "posted"
    assert posted["body"] == "PRS body"
    assert posted["label"] == "PRS readiness comment"
    assert redis_conn.get("prs:comment:42:octo/repo:7:abc1234") == "1"


def test_emit_prs_pr_comment_impl_skips_when_disabled(monkeypatch):
    monkeypatch.setattr(prs_tasks, "get_settings", lambda: _settings(PRS_PLATFORM_PR_COMMENT_ENABLED=False))

    result = prs_tasks._emit_prs_pr_comment_impl(
        org_id=42,
        project_id=11,
        repo_full_name="octo/repo",
        pr_number=7,
        base_branch="main",
        head_sha="abc1234",
        redis_client=_FakeRedis(),
    )

    assert result == {"ok": True, "status": "comment_disabled"}


def test_sync_project_prs_after_baseline_dispatches_recent_rows(monkeypatch):
    rows = [
        SimpleNamespace(
            repo_full_name="octo/repo",
            pr_number=17,
            base_branch="main",
            latest_head_sha="abc1234",
            head_sha="old1234",
        ),
        SimpleNamespace(
            repo_full_name=None,
            pr_number=None,
            base_branch="main",
            latest_head_sha=None,
            head_sha=None,
        ),
    ]

    class _FakeQuery:
        def filter(self, *args, **kwargs):
            return self

        def order_by(self, *args, **kwargs):
            return self

        def limit(self, *args, **kwargs):
            return self

        def all(self):
            return rows

    class _FakeSession:
        def query(self, model):
            return _FakeQuery()

    class _SessionCtx:
        def __enter__(self):
            return _FakeSession()

        def __exit__(self, exc_type, exc, tb):
            return False

    dispatched = []

    class _Task:
        def apply_async(self, *, kwargs, queue):
            dispatched.append({"kwargs": kwargs, "queue": queue})

    monkeypatch.setattr(prs_tasks, "get_settings", lambda: _settings())
    monkeypatch.setattr(prs_tasks, "get_db_session", lambda: _SessionCtx())

    result = prs_tasks._sync_project_prs_after_baseline_impl(
        org_id=42,
        project_id=11,
        max_prs=5,
        dispatch_task=_Task(),
    )

    assert result == {"ok": True, "status": "queued", "dispatched": 1}
    assert dispatched[0]["kwargs"]["pr_number"] == 17
    assert dispatched[0]["queue"] == "analysis"
