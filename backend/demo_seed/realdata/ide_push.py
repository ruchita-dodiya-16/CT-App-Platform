"""Push industry IDE/session traces through the governance analyze endpoint."""

from __future__ import annotations

from typing import Any, Mapping, Optional

from demo_seed.realdata._push_common import (
    developer_lookup,
    org_id_for_push,
    provider_api_base,
    repo_lookup,
    run_cli,
    stable_hash,
    token_or_placeholder,
    trace_timestamp,
)
from demo_seed.realdata.utils import HttpClient, PushResult, idempotency_tag, load_pack

DEFAULT_API_BASE = "http://localhost:8000/api/v1"


def _client(secret: Mapping[str, Any], dry_run: bool) -> HttpClient:
    token = token_or_placeholder(
        secret,
        ("api_key", "platform_api_token", "token", "access_token"),
        "platform API token for governance analyze",
        dry_run=dry_run,
    )
    return HttpClient(
        base_url=provider_api_base(secret, DEFAULT_API_BASE),
        dry_run=dry_run,
        headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
    )


def _payload(
    industry: str,
    provider: str,
    session: Mapping[str, Any],
    trace: Mapping[str, Any],
    developers: Mapping[str, Mapping[str, Any]],
    repos: Mapping[str, Mapping[str, Any]],
) -> dict[str, Any]:
    developer = developers.get(str(session.get("developer_id")), {})
    repo = repos.get(str(session.get("repo_id")), {})
    event_type = str(trace.get("event_type") or "afterAgentResponse")
    prompt = trace.get("prompt_text")
    command = trace.get("command") or (trace.get("tool_output_summary") if "Shell" in event_type else None)
    file_paths = [item.get("file_path") for item in session.get("code_attributions") or [] if item.get("file_path")]
    payload = {
        "event_type": event_type,
        "hook_event_name": event_type,
        "ide_source": session.get("ide_source") or provider,
        "conversation_id": session.get("conversation_id"),
        "generation_id": f"{session.get('id')}-{trace.get('offset_seconds', 0)}",
        "repo_name": repo.get("full_name") or repo.get("name") or session.get("repo_id"),
        "branch_name": session.get("branch_name"),
        "working_directory": f"/workspace/{repo.get('name') or session.get('repo_id')}",
        "user_email": developer.get("email"),
        "model_id": trace.get("model_id") or session.get("model_id"),
        "input_tokens": trace.get("input_tokens"),
        "output_tokens": trace.get("output_tokens"),
        "generation_outcome": trace.get("generation_outcome"),
        "prompt_hash": stable_hash(str(prompt)) if prompt else None,
        "hook_latency_ms": trace.get("hook_latency_ms"),
        "workspace_path": f"/demo/{industry}/{repo.get('name') or session.get('repo_id')}",
        "cursor_version": trace.get("cursor_version") or "demo-pack",
        "composer_mode": session.get("composer_mode"),
        "is_background_agent": bool(session.get("is_background_agent", False)),
        "tool_duration_ms": trace.get("tool_duration_ms"),
        "tool_output_summary": trace.get("tool_output_summary"),
        "stop_status": trace.get("stop_status"),
        "loop_count": trace.get("loop_count"),
        "context_usage_percent": trace.get("context_usage_percent") or trace.get("context_usage_pct"),
        "context_tokens": trace.get("context_tokens"),
        "session_reason": session.get("end_reason"),
        "exit_code": trace.get("exit_code"),
        "metadata": {
            "industry": industry,
            "session_id": session.get("id"),
            "tier": session.get("tier"),
            "initiative_key": session.get("initiative_key"),
            "fixture_timestamp": trace_timestamp(session, trace),
            "expected_verdict": trace.get("verdict"),
            "policy_name": trace.get("policy_name"),
            "reason": trace.get("reason"),
        },
    }
    if prompt:
        payload["prompt"] = prompt
    if command:
        payload["command"] = command
    if trace.get("code_snippet"):
        payload["code_snippet"] = trace.get("code_snippet")
    if file_paths:
        payload["file_path"] = file_paths[0]
        payload["modified_files"] = file_paths
    return {key: value for key, value in payload.items() if value is not None}


def push(
    industry: str,
    pack: Optional[Mapping[str, Any]] = None,
    secrets: Optional[Mapping[str, Any]] = None,
    dry_run: bool = False,
    **_: Any,
) -> dict[str, Any]:
    """Post session traces to /governance/policies/analyze."""
    pack = pack or load_pack(industry)
    secret = dict(secrets or {})
    provider = str(((pack.get("org") or {}).get("plugins") or {}).get("ide") or "ide")
    result = PushResult(provider=provider, industry=industry, dry_run=dry_run)
    client = _client(secret, dry_run)
    org_id = org_id_for_push(pack, secret, dry_run=dry_run)
    developers = developer_lookup(pack)
    repos = repo_lookup(pack)

    for session in pack.get("sessions") or []:
        for trace in session.get("traces") or []:
            tag = idempotency_tag(industry, provider, f"{session.get('id')}:{trace.get('offset_seconds', 0)}")
            payload = _payload(industry, provider, session, trace, developers, repos)
            result.plan(
                "post_trace",
                session_id=session.get("id"),
                event_type=trace.get("event_type"),
                expected_verdict=trace.get("verdict"),
                org_id=org_id,
                tag=tag,
            )
            if dry_run:
                continue
            try:
                response = client.request_json("POST", "/governance/policies/analyze", json_body=payload)
                result.record(
                    "posted_trace",
                    session_id=session.get("id"),
                    event_type=trace.get("event_type"),
                    verdict=response.get("verdict"),
                )
            except Exception as exc:  # pragma: no cover - live provider behavior
                result.error("post_trace", exc, session_id=session.get("id"), event_type=trace.get("event_type"))
    return result.as_dict()


def main() -> int:
    return run_cli(provider="cursor", category="ide", push_func=push, description="Push demo IDE traces into governance analyze")


if __name__ == "__main__":
    raise SystemExit(main())
