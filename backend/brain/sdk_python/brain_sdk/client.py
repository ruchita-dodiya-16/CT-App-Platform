"""Async + sync Brain SDK clients."""

from __future__ import annotations

import asyncio
from collections.abc import Mapping
from typing import Any

from brain_sdk._http import _AsyncTransport
from brain_sdk.models import (
    AgentSpec,
    AssembleRequest,
    ContextBundle,
    ProposedAction,
    ReadinessExplain,
    ReadinessHistory,
    ReadinessPreview,
    ReadinessSnapshot,
    VerifyResult,
)


class _ChangeAccessor:
    def __init__(self, *, change_id: str, client: AsyncBrainClient) -> None:
        self._change_id = change_id
        self._client = client

    async def get(self, *, org_id: int) -> dict[str, Any]:
        return await self._client._t.request(
            "GET", f"/v1/changes/{self._change_id}", params={"org_id": org_id}
        )

    async def timeline(self, *, org_id: int) -> dict[str, Any]:
        return await self._client._t.request(
            "GET", f"/v1/changes/{self._change_id}/timeline", params={"org_id": org_id}
        )

    async def readiness(self, *, org_id: int) -> ReadinessSnapshot:
        raw = await self._client._t.request(
            "GET", f"/v1/changes/{self._change_id}/readiness"
        )
        return ReadinessSnapshot.model_validate(raw)

    async def readiness_history(
        self, *, org_id: int, limit: int = 50, before: Any | None = None
    ) -> ReadinessHistory:
        params: dict[str, Any] = {"org_id": org_id, "limit": limit}
        if before is not None:
            params["before"] = before.isoformat() if hasattr(before, "isoformat") else before
        raw = await self._client._t.request(
            "GET",
            f"/v1/changes/{self._change_id}/readiness/history",
            params=params,
        )
        return ReadinessHistory.model_validate(raw)

    async def readiness_preview(
        self,
        *,
        org_id: int,
        agent: AgentSpec | Mapping[str, Any],
        proposed_action: ProposedAction | Mapping[str, Any],
        idempotency_key: str | None = None,
    ) -> ReadinessPreview:
        body = {
            "agent": agent.model_dump() if isinstance(agent, AgentSpec) else dict(agent),
            "proposed_action": (
                proposed_action.model_dump()
                if isinstance(proposed_action, ProposedAction)
                else dict(proposed_action)
            ),
        }
        raw = await self._client._t.request(
            "POST",
            f"/v1/changes/{self._change_id}/readiness/preview",
            json=body,
            params={"org_id": org_id},
        )
        return ReadinessPreview.model_validate(raw)

    async def readiness_explain(self, *, org_id: int) -> ReadinessExplain:
        raw = await self._client._t.request(
            "GET",
            f"/v1/changes/{self._change_id}/readiness/explain",
            params={"org_id": org_id},
        )
        return ReadinessExplain.model_validate(raw)

    async def verify(
        self,
        *,
        org_id: int,
        agent: AgentSpec | Mapping[str, Any],
        action: ProposedAction | Mapping[str, Any],
        explain: bool = False,
    ) -> VerifyResult:
        body = {
            "org_id": org_id,
            "agent": agent.model_dump()
            if isinstance(agent, AgentSpec)
            else dict(agent),
            "proposed_action": (
                action.model_dump()
                if isinstance(action, ProposedAction)
                else dict(action)
            ),
        }
        path = f"/v1/changes/{self._change_id}/verify"
        if explain:
            path += "?explain=true"
        raw = await self._client._t.request("POST", path, json=body)
        return VerifyResult.model_validate(raw)


class AsyncBrainClient:
    """Primary async client. Reuse the same instance across requests."""

    def __init__(
        self,
        base_url: str,
        *,
        token: str | None = None,
        timeout_s: float = 5.0,
        retries: int = 3,
    ) -> None:
        self._t = _AsyncTransport(
            base_url=base_url, token=token, timeout_s=timeout_s, retries=retries
        )

    async def aclose(self) -> None:
        await self._t.aclose()

    # ---- atoms -------------------------------------------------------------
    async def list_atoms(
        self,
        *,
        org_id: int,
        type: str | None = None,
        change_id: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> list[dict[str, Any]]:
        params = {"org_id": org_id, "limit": limit, "offset": offset}
        if type:
            params["type"] = type
        if change_id:
            params["change_id"] = change_id
        result = await self._t.request("GET", "/v1/atoms", params=params)
        return result.get("items") if isinstance(result, dict) else result

    async def get_atom(self, atom_id: str, *, org_id: int) -> dict[str, Any]:
        return await self._t.request(
            "GET", f"/v1/atoms/{atom_id}", params={"org_id": org_id}
        )

    async def get_evidence(self, atom_id: str, *, org_id: int) -> dict[str, Any]:
        return await self._t.request(
            "GET", f"/v1/atoms/{atom_id}/evidence", params={"org_id": org_id}
        )

    async def emit_atom(self, atom: Mapping[str, Any]) -> dict[str, Any]:
        return await self._t.request("POST", "/v1/atoms", json=dict(atom))

    # ---- queries -----------------------------------------------------------
    async def query(
        self, query: str, *, org_id: int, limit: int = 50
    ) -> list[dict[str, Any]]:
        body = {"query": query, "org_id": org_id, "limit": limit}
        result = await self._t.request("POST", "/v1/query", json=body)
        return result.get("items") if isinstance(result, dict) else result

    # ---- context -----------------------------------------------------------
    async def context(
        self, request: AssembleRequest | Mapping[str, Any]
    ) -> ContextBundle:
        body = (
            request.model_dump()
            if isinstance(request, AssembleRequest)
            else dict(request)
        )
        raw = await self._t.request("POST", "/v1/context", json=body)
        return ContextBundle.model_validate(raw)

    # ---- feedback ----------------------------------------------------------
    async def feedback(
        self,
        *,
        org_id: int,
        actor: str,
        atom_id: str | None,
        change_id: str | None,
        verdict: str,
        rationale: str | None = None,
        surface: str = "frontend",
    ) -> dict[str, Any]:
        return await self._t.request(
            "POST",
            "/v1/feedback",
            json={
                "org_id": org_id,
                "actor": actor,
                "atom_id": atom_id,
                "change_id": change_id,
                "verdict": verdict,
                "surface": surface,
                "rationale": rationale,
            },
        )

    # ---- change accessor ---------------------------------------------------
    def change(self, change_id: str) -> _ChangeAccessor:
        return _ChangeAccessor(change_id=change_id, client=self)


class BrainClient:
    """Sync convenience wrapper. Spins an event loop per call. For scripts."""

    def __init__(
        self, base_url: str, *, token: str | None = None, timeout_s: float = 5.0
    ) -> None:
        self._async = AsyncBrainClient(base_url, token=token, timeout_s=timeout_s)

    def _run(self, coro: Any) -> Any:
        try:
            loop = asyncio.get_event_loop()
            if loop.is_running():
                raise RuntimeError(
                    "BrainClient sync API cannot be used inside an active event loop"
                )
        except RuntimeError:
            pass
        return asyncio.run(coro)

    def list_atoms(self, **kwargs: Any) -> list[dict[str, Any]]:
        return self._run(self._async.list_atoms(**kwargs))

    def get_atom(self, atom_id: str, **kwargs: Any) -> dict[str, Any]:
        return self._run(self._async.get_atom(atom_id, **kwargs))

    def query(self, query: str, **kwargs: Any) -> list[dict[str, Any]]:
        return self._run(self._async.query(query, **kwargs))

    def context(self, request: AssembleRequest | Mapping[str, Any]) -> ContextBundle:
        return self._run(self._async.context(request))

    def feedback(self, **kwargs: Any) -> dict[str, Any]:
        return self._run(self._async.feedback(**kwargs))

    def change(self, change_id: str) -> "_SyncChangeAccessor":
        return _SyncChangeAccessor(change_id=change_id, client=self)

    def close(self) -> None:
        self._run(self._async.aclose())


class _SyncChangeAccessor:
    def __init__(self, *, change_id: str, client: BrainClient) -> None:
        self._change_id = change_id
        self._client = client

    def timeline(self, *, org_id: int) -> dict[str, Any]:
        return self._client._run(
            self._client._async.change(self._change_id).timeline(org_id=org_id)
        )

    def readiness(self, *, org_id: int) -> ReadinessSnapshot:
        return self._client._run(
            self._client._async.change(self._change_id).readiness(org_id=org_id)
        )

    def readiness_history(
        self, *, org_id: int, limit: int = 50, before: Any | None = None
    ) -> ReadinessHistory:
        return self._client._run(
            self._client._async.change(self._change_id).readiness_history(
                org_id=org_id, limit=limit, before=before
            )
        )

    def readiness_preview(
        self,
        *,
        org_id: int,
        agent: AgentSpec | Mapping[str, Any],
        proposed_action: ProposedAction | Mapping[str, Any],
        idempotency_key: str | None = None,
    ) -> ReadinessPreview:
        return self._client._run(
            self._client._async.change(self._change_id).readiness_preview(
                org_id=org_id,
                agent=agent,
                proposed_action=proposed_action,
                idempotency_key=idempotency_key,
            )
        )

    def readiness_explain(self, *, org_id: int) -> ReadinessExplain:
        return self._client._run(
            self._client._async.change(self._change_id).readiness_explain(org_id=org_id)
        )

    def verify(
        self,
        *,
        org_id: int,
        agent: AgentSpec | Mapping[str, Any],
        action: ProposedAction | Mapping[str, Any],
        explain: bool = False,
    ) -> VerifyResult:
        return self._client._run(
            self._client._async.change(self._change_id).verify(
                org_id=org_id, agent=agent, action=action, explain=explain
            )
        )
