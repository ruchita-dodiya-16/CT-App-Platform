"""Tests for Azure DevOps plugin service-hook auto-registration and event handling.

Covers:
- Service hook registration on connect (all orgs/projects)
- Service hook cleanup on disconnect
- handle_webhook for push, PR, build, release, pipeline events
- _get_webhook_url and _get_webhook_secret helpers
- _publisher_for_event mapping
"""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from unittest.mock import (
    AsyncMock,
    MagicMock,
    patch,
)

import pytest

from plugins.version_control.azure_devops.plugin import (
    SERVICE_HOOK_EVENTS,
    AzureDevOpsPlugin,
)


@pytest.fixture
def ado():
    return AzureDevOpsPlugin()


@pytest.fixture
def mock_orgs():
    return [
        {"id": "org-1", "name": "my-org"},
    ]


@pytest.fixture
def mock_projects():
    return [
        {"id": "proj-1", "name": "MyProject"},
        {"id": "proj-2", "name": "OtherProject"},
    ]


class TestWebhookUrlHelpers:
    def test_get_webhook_url_default(self, ado):
        with patch.dict(os.environ, {}, clear=True):
            os.environ.pop("API_BASE_URL", None)
            os.environ.pop("API_BASE", None)
            url = ado._get_webhook_url(42)
        assert "/v1/plugins/azure_devops/webhooks" in url
        assert "org_id=42" in url

    def test_get_webhook_url_custom(self, ado):
        with patch.dict(
            os.environ,
            {"API_BASE_URL": "https://api.example.com"},
        ):
            url = ado._get_webhook_url(7)
        assert url.startswith("https://api.example.com")

    def test_get_webhook_secret_default(self, ado):
        with patch.dict(os.environ, {}, clear=True):
            os.environ.pop("ADO_WEBHOOK_SECRET", None)
            secret = ado._get_webhook_secret(10)
        assert secret == "ct_ado_wh_10"

    def test_get_webhook_secret_env(self, ado):
        with patch.dict(
            os.environ,
            {"ADO_WEBHOOK_SECRET": "ado_secret"},
        ):
            secret = ado._get_webhook_secret(10)
        assert secret == "ado_secret"


class TestPublisherMapping:
    def test_git_events(self, ado):
        assert ado._publisher_for_event("git.push") == "tfs"
        assert ado._publisher_for_event("git.pullrequest.created") == "tfs"

    def test_build_events(self, ado):
        assert ado._publisher_for_event("build.complete") == "tfs"

    def test_release_events(self, ado):
        pub = ado._publisher_for_event("ms.vss-release.deployment-completed-event")
        assert pub == "rm"

    def test_pipeline_events(self, ado):
        pub = ado._publisher_for_event("ms.vss-pipelines.run-state-changed-event")
        assert pub == "pipelines"


class TestServiceHookRegistration:
    @pytest.mark.asyncio
    async def test_register_success(self, ado, mock_orgs, mock_projects):
        ado._list_organizations = AsyncMock(return_value=mock_orgs)
        ado._list_projects = AsyncMock(return_value=mock_projects)

        mock_response = MagicMock()
        mock_response.status_code = 201
        mock_response.json.return_value = {"id": "sub-1"}

        with patch(
            "plugins.version_control.azure_devops.plugin._ado_post",
            new_callable=AsyncMock,
            return_value=mock_response,
        ):
            result = await ado._register_service_hooks(org_id=1, token="test-token")

        n_events = len(SERVICE_HOOK_EVENTS)
        n_projects = len(mock_projects)
        expected = n_events * n_projects
        assert len(result["registered"]) == expected
        assert len(result["failed"]) == 0

    @pytest.mark.asyncio
    async def test_register_conflict_existing(self, ado, mock_orgs):
        ado._list_organizations = AsyncMock(return_value=mock_orgs)
        ado._list_projects = AsyncMock(
            return_value=[
                {"id": "p1", "name": "Proj1"},
            ]
        )

        mock_response = MagicMock()
        mock_response.status_code = 409

        with patch(
            "plugins.version_control.azure_devops.plugin._ado_post",
            new_callable=AsyncMock,
            return_value=mock_response,
        ):
            result = await ado._register_service_hooks(1, "tok")

        for entry in result["registered"]:
            assert entry["note"] == "already_exists"

    @pytest.mark.asyncio
    async def test_register_list_orgs_fails(self, ado):
        ado._list_organizations = AsyncMock(side_effect=RuntimeError("auth failed"))
        result = await ado._register_service_hooks(1, "tok")
        assert "error" in result
        assert len(result["registered"]) == 0


class TestServiceHookCleanup:
    @pytest.mark.asyncio
    async def test_cleanup_removes_matching_hooks(self, ado, mock_orgs):
        ado._list_organizations = AsyncMock(return_value=mock_orgs)
        hook_url = ado._get_webhook_url(1)
        subs_data = {
            "value": [
                {
                    "id": "sub-1",
                    "consumerInputs": {"url": hook_url},
                },
                {
                    "id": "sub-2",
                    "consumerInputs": {"url": "https://other.com"},
                },
            ]
        }
        mock_delete = MagicMock()
        mock_delete.status_code = 204

        with (
            patch(
                "plugins.version_control.azure_devops.plugin._ado_get",
                new_callable=AsyncMock,
                return_value=subs_data,
            ),
            patch(
                "plugins.version_control.azure_devops.plugin._ado_delete",
                new_callable=AsyncMock,
                return_value=mock_delete,
            ),
        ):
            removed = await ado._cleanup_service_hooks(1, "tok")

        assert removed == 1


class TestConnectWithServiceHooks:
    @pytest.mark.asyncio
    async def test_connect_registers_hooks(self, ado):
        ado.verify_token = AsyncMock(
            return_value={
                "ok": True,
                "display_name": "Test User",
                "email": "t@e.com",
                "id": "u1",
            }
        )
        ado._probe_service_hook_access = AsyncMock(return_value={"ok": True, "org": "o"})
        ado._register_service_hooks = AsyncMock(
            return_value={
                "registered": [
                    {
                        "org": "o",
                        "project": "p",
                        "event": "git.push",
                        "sub_id": "s1",
                    }
                ],
                "failed": [],
            }
        )
        ado.persist_connection = MagicMock(
            return_value={
                "id": 10,
                "plugin_id": "azure_devops",
                "status": "connected",
                "integration_identifier": "Test User",
            }
        )

        result = await ado.connect(
            org_id=1,
            config={"access_token": "tok"},
            user={"id": 5},
        )

        assert result["status"] == "connected"
        assert result["hooks_registered"] == 1
        assert result["hooks_failed"] == 0
        ado._register_service_hooks.assert_called_once()

    @pytest.mark.asyncio
    async def test_connect_no_token(self, ado):
        result = await ado.connect(1, {})
        assert result["status"] == "error"
        assert "access_token" in result["error"]


class TestDisconnectWithCleanup:
    @pytest.mark.asyncio
    async def test_disconnect_cleans_hooks(self, ado):
        ado.get_stored_token = MagicMock(return_value="tok")
        ado._cleanup_service_hooks = AsyncMock(return_value=5)
        ado.persist_disconnection = MagicMock()

        await ado.disconnect(org_id=1)

        ado._cleanup_service_hooks.assert_called_once()
        ado.persist_disconnection.assert_called_once()


class TestHandleWebhookEvents:
    @pytest.mark.asyncio
    async def test_push_event(self, ado):
        payload = {
            "eventType": "git.push",
            "resource": {
                "repository": {
                    "name": "my-repo",
                    "project": {"name": "MyProj"},
                },
                "commits": [
                    {"commitId": "c1"},
                    {"commitId": "c2"},
                ],
                "pushedBy": {"displayName": "Dev User"},
                "refUpdates": [
                    {
                        "name": "refs/heads/main",
                        "oldObjectId": "aaa",
                        "newObjectId": "bbb",
                    }
                ],
            },
            "message": {"text": "Pushed to main"},
        }
        result = await ado.handle_webhook(1, payload, {})
        assert result["event_type"] == "ado.git.push"
        assert result["repository"] == "my-repo"
        assert result["commit_count"] == 2
        assert result["pushed_by"] == "Dev User"
        assert result["ref"] == "refs/heads/main"

    @pytest.mark.asyncio
    async def test_pr_created_event(self, ado):
        payload = {
            "eventType": "git.pullrequest.created",
            "resource": {
                "pullRequestId": 99,
                "title": "Add feature",
                "status": "active",
                "sourceRefName": "refs/heads/feature",
                "targetRefName": "refs/heads/main",
                "createdBy": {"displayName": "Author"},
                "mergeStatus": "notSet",
                "repository": {"name": "repo-x"},
            },
            "message": {"text": "PR created"},
        }
        result = await ado.handle_webhook(1, payload, {})
        assert result["event_type"] == "ado.git.pullrequest.created"
        assert result["pr_id"] == 99
        assert result["pr_title"] == "Add feature"
        assert result["source_branch"] == "feature"
        assert result["target_branch"] == "main"

    @pytest.mark.asyncio
    async def test_build_complete_event(self, ado):
        payload = {
            "eventType": "build.complete",
            "resource": {
                "buildNumber": "20240101.1",
                "status": "completed",
                "result": "succeeded",
                "definition": {"name": "CI Pipeline"},
                "sourceBranch": "refs/heads/main",
                "requestedFor": {"displayName": "Builder"},
            },
            "message": {"text": "Build completed"},
        }
        result = await ado.handle_webhook(1, payload, {})
        assert result["event_type"] == "ado.build.complete"
        assert result["build_number"] == "20240101.1"
        assert result["build_result"] == "succeeded"
        assert result["pipeline_name"] == "CI Pipeline"

    @pytest.mark.asyncio
    async def test_release_event(self, ado):
        payload = {
            "eventType": ("ms.vss-release.deployment-completed-event"),
            "resource": {
                "release": {"name": "Release-42"},
                "environment": {
                    "name": "production",
                    "status": "succeeded",
                },
            },
            "message": {"text": "Deployment completed"},
        }
        result = await ado.handle_webhook(1, payload, {})
        assert "release" in result["event_type"]
        assert result["release_name"] == "Release-42"
        assert result["environment"] == "production"

    @pytest.mark.asyncio
    async def test_pipeline_event(self, ado):
        payload = {
            "eventType": ("ms.vss-pipelines.run-state-changed-event"),
            "resource": {
                "pipeline": {"name": "My Pipeline"},
                "run": {
                    "state": "completed",
                    "result": "succeeded",
                },
            },
            "message": {"text": "Pipeline done"},
        }
        result = await ado.handle_webhook(1, payload, {})
        assert "pipelines" in result["event_type"]
        assert result["pipeline_name"] == "My Pipeline"
        assert result["run_state"] == "completed"
        assert result["run_result"] == "succeeded"

    @pytest.mark.asyncio
    async def test_unknown_event(self, ado):
        payload = {
            "eventType": "some.unknown.event",
            "resource": {},
            "message": {},
        }
        result = await ado.handle_webhook(1, payload, {})
        assert result["event_type"] == "ado.some.unknown.event"
        assert result["status"] == "processed"


class TestAzureOAuthScopes:
    """Plugin delegates scopes via .default; required perms are documented in REQUIRED_DELEGATED_PERMISSIONS."""

    def test_plugin_scope_includes_offline_access(self):
        plugin = AzureDevOpsPlugin()
        scope = plugin.FULL_SCOPES
        # .default scope is used for Entra ID — all delegated perms included
        assert "offline_access" in scope
        assert ".default" in scope

    def test_plugin_required_permissions_include_hooks_and_code(self):
        plugin = AzureDevOpsPlugin()
        perms = plugin.REQUIRED_DELEGATED_PERMISSIONS
        perm_str = " ".join(perms).lower()
        assert "hooks" in perm_str
        assert "vso.code" in perm_str
        assert "vso.build" in perm_str
        assert "vso.project" in perm_str


class TestScopeRequiresHooks:
    """_scope_requires_hooks utility validation."""

    def test_empty_scope_passes(self):
        from plugins.version_control.azure_devops.plugin import (
            _scope_requires_hooks,
        )

        assert _scope_requires_hooks("") is True
        assert _scope_requires_hooks(None) is True

    def test_default_scope_passes(self):
        from plugins.version_control.azure_devops.plugin import (
            _scope_requires_hooks,
        )

        assert _scope_requires_hooks("499b84ac-1321-427f-aa17-267ca6975798/.default offline_access")

    def test_hooks_write_scope_passes(self):
        from plugins.version_control.azure_devops.plugin import (
            _scope_requires_hooks,
        )

        assert _scope_requires_hooks("499b84ac/vso.code 499b84ac/vso.hooks_write")

    def test_scope_without_hooks_fails(self):
        from plugins.version_control.azure_devops.plugin import (
            _scope_requires_hooks,
        )

        assert not _scope_requires_hooks("499b84ac/vso.code 499b84ac/vso.project")


class TestProbeServiceHookAccess:
    """_probe_service_hook_access validates admin permissions."""

    @pytest.mark.asyncio
    async def test_probe_success(self, ado, mock_orgs):
        ado._list_organizations = AsyncMock(return_value=mock_orgs)
        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.json.return_value = {"value": []}

        with patch("plugins.version_control.azure_devops.plugin.httpx.AsyncClient") as mock_client_cls:
            mock_client = AsyncMock()
            mock_client.get = AsyncMock(return_value=mock_resp)
            mock_client.__aenter__ = AsyncMock(return_value=mock_client)
            mock_client.__aexit__ = AsyncMock(return_value=False)
            mock_client_cls.return_value = mock_client

            result = await ado._probe_service_hook_access("test-token")
        assert result["ok"] is True

    @pytest.mark.asyncio
    async def test_probe_forbidden(self, ado, mock_orgs):
        ado._list_organizations = AsyncMock(return_value=mock_orgs)
        mock_resp = MagicMock()
        mock_resp.status_code = 403

        with patch("plugins.version_control.azure_devops.plugin.httpx.AsyncClient") as mock_client_cls:
            mock_client = AsyncMock()
            mock_client.get = AsyncMock(return_value=mock_resp)
            mock_client.__aenter__ = AsyncMock(return_value=mock_client)
            mock_client.__aexit__ = AsyncMock(return_value=False)
            mock_client_cls.return_value = mock_client

            result = await ado._probe_service_hook_access("test-token")
        assert result["ok"] is False
        assert "403" in result["reason"]

    @pytest.mark.asyncio
    async def test_probe_no_orgs(self, ado):
        ado._list_organizations = AsyncMock(return_value=[])
        result = await ado._probe_service_hook_access("test-token")
        assert result["ok"] is False
        assert "No Azure DevOps organizations" in result["reason"]


class TestConnectRejectsInsufficientAccess:
    """connect() must reject tokens that lack hook permissions."""

    @pytest.mark.asyncio
    async def test_connect_rejects_scope_without_hooks(self, ado):
        ado.verify_token = AsyncMock(
            return_value={
                "ok": True,
                "display_name": "user",
            }
        )
        result = await ado.connect(
            org_id=1,
            config={
                "access_token": "tok",
                "scope": "499b84ac/vso.code 499b84ac/vso.project",
            },
        )
        assert result["status"] == "error"
        assert "vso.hooks_write" in result["error"]

    @pytest.mark.asyncio
    async def test_connect_rejects_failed_probe(self, ado):
        ado.verify_token = AsyncMock(
            return_value={
                "ok": True,
                "display_name": "user",
            }
        )
        ado._probe_service_hook_access = AsyncMock(
            return_value={
                "ok": False,
                "reason": "HTTP 403 — insufficient permissions.",
            }
        )
        result = await ado.connect(
            org_id=1,
            config={"access_token": "tok"},
        )
        assert result["status"] == "error"
        assert "admin-level access" in result["error"]

    @pytest.mark.asyncio
    async def test_connect_warns_when_all_hooks_failed(self, ado):
        """When all hook registrations fail, connect succeeds with warning.

        Hook registration requires a publicly-reachable callback URL. In local
        dev (localhost) this always fails, so the plugin treats failures as
        warnings and allows the connection to proceed.
        """
        ado.verify_token = AsyncMock(
            return_value={
                "ok": True,
                "display_name": "user",
            }
        )
        ado._probe_service_hook_access = AsyncMock(return_value={"ok": True, "org": "my-org"})
        ado._register_service_hooks = AsyncMock(
            return_value={
                "registered": [],
                "failed": [
                    {
                        "org": "my-org",
                        "project": "proj",
                        "event": "git.push",
                        "status": 403,
                        "error": "HTTP 403 forbidden",
                    }
                ],
            }
        )
        ado.persist_connection = MagicMock(
            return_value={
                "id": 10,
                "plugin_id": "azure_devops",
                "status": "connected",
                "integration_identifier": "user",
            }
        )

        result = await ado.connect(
            org_id=1,
            config={"access_token": "tok"},
        )
        # Connection succeeds but with a warning about hooks
        assert result["status"] == "connected"
        assert result.get("warning") is not None
        assert "Could not register any service hooks" in result["warning"]
