"""Push industry Slack fixtures into a real Slack workspace."""

from __future__ import annotations

from typing import Any, Mapping, Optional

from demo_seed.realdata._push_common import provider_api_base, run_cli, token_or_placeholder
from demo_seed.realdata.utils import HttpClient, PushResult, idempotency_tag, load_pack

SLACK_API = "https://slack.com/api"


def _client(secret: Mapping[str, Any], dry_run: bool) -> HttpClient:
    token = token_or_placeholder(secret, ("bot_token", "token", "access_token"), "Slack bot token", dry_run=dry_run)
    return HttpClient(
        base_url=provider_api_base(secret, SLACK_API),
        dry_run=dry_run,
        headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json; charset=utf-8"},
    )


def _slack(client: HttpClient, method: str, path: str, body: Mapping[str, Any]) -> dict[str, Any]:
    data = client.request_json(method, path, json_body=body)
    if data.get("dry_run"):
        return data
    if not data.get("ok"):
        raise RuntimeError(f"Slack API error for {path}: {data.get('error', 'unknown_error')}")
    return data


def _message_text(message: Mapping[str, Any], tag: str) -> str:
    return f"{message.get('text', '')}\n\n`{tag}`"


def push(
    industry: str,
    pack: Optional[Mapping[str, Any]] = None,
    secrets: Optional[Mapping[str, Any]] = None,
    dry_run: bool = False,
    **_: Any,
) -> dict[str, Any]:
    """Create configured channels when possible and post fixture messages."""
    pack = pack or load_pack(industry)
    secret = dict(secrets or {})
    result = PushResult(provider="slack", industry=industry, dry_run=dry_run)
    client = _client(secret, dry_run)
    slack = pack.get("slack") or {}

    channel_ids: dict[str, str] = {}
    for channel in slack.get("channels", []):
        name = str(channel.get("name") or channel.get("id") or "").lstrip("#")
        if not name:
            continue
        tag = idempotency_tag(industry, "slack", name)
        result.plan("ensure_channel", channel=name, purpose=channel.get("purpose"), tag=tag)
        if dry_run:
            channel_ids[name] = f"#{name}"
            continue
        try:
            created = client.request_json("POST", "/conversations.create", json_body={"name": name})
            if created.get("ok"):
                channel_ids[name] = created.get("channel", {}).get("id", name)
                result.record("created_channel", channel=name, channel_id=channel_ids[name])
            elif created.get("error") == "name_taken":
                channel_ids[name] = f"#{name}"
                result.record("channel_exists", channel=name)
            else:
                raise RuntimeError(f"Slack API error for conversations.create: {created.get('error')}")
        except Exception as exc:  # pragma: no cover - live provider behavior
            result.error("ensure_channel", exc, channel=name)
            channel_ids[name] = f"#{name}"

    for message in slack.get("messages", []):
        channel = str(message.get("channel") or "").lstrip("#")
        tag = idempotency_tag(industry, "slack", f"{channel}:{message.get('related_session_id') or message.get('text')}")
        result.plan("post_message", channel=channel, related_session_id=message.get("related_session_id"), tag=tag)
        if dry_run:
            continue
        try:
            response = _slack(
                client,
                "POST",
                "/chat.postMessage",
                {"channel": channel_ids.get(channel, f"#{channel}"), "text": _message_text(message, tag)},
            )
            result.record("posted_message", channel=channel, ts=response.get("ts"))
        except Exception as exc:  # pragma: no cover - live provider behavior
            result.error("post_message", exc, channel=channel)
    return result.as_dict()


def main() -> int:
    return run_cli(provider="slack", category="chat", push_func=push, description="Push demo chat fixtures into Slack")


if __name__ == "__main__":
    raise SystemExit(main())
