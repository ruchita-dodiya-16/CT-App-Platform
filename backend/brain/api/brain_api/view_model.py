"""User-facing projection of Change atoms.

Brain-api stores atoms with stable internal identifiers (``change_id``,
``atom_id``) that are valuable for cross-referencing but meaningless to the
end-user that sees them in a dashboard or MCP response. This module derives
the human-readable ``display`` block (PR number(s), title, repo, URL) that
every read-side route can attach to responses without changing the existing
shape — clients that don't know about ``display`` keep working as before.

Mirrors :func:`backend.services.brain_bridge.integrations.normalise_change_item`
so the platform proxy and the brain-api itself agree on the projection. We
intentionally do not import the platform module from inside brain-api (Brain
must remain independently deployable).
"""

from __future__ import annotations

from collections.abc import Mapping
import re
from typing import Any


_PLACEHOLDER_RE = re.compile(r"<[A-Z_]+>")


def _coalesce(*vals: Any) -> Any:
    for v in vals:
        if v not in (None, ""):
            return v
    return None


def _is_placeholder(value: Any) -> bool:
    text = str(value or "").strip()
    return text.startswith("<") and text.endswith(">")


def _clean_value(value: Any) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    if not text or _is_placeholder(text):
        return None
    return text


def _context_label(item: Mapping[str, Any], payload: Mapping[str, Any]) -> str | None:
    """Best human label for replacing old stored redaction placeholders."""
    repo = _clean_value(
        _coalesce(
            payload.get("repo_name"),
            payload.get("repo"),
            payload.get("full_name"),
            item.get("repo_name"),
            item.get("repo"),
        )
    )
    if repo:
        return repo
    owner = _clean_value(
        _coalesce(
            payload.get("primary_owner"),
            payload.get("owner"),
            payload.get("author"),
            payload.get("actor"),
            item.get("owner"),
            item.get("author"),
        )
    )
    return owner


def _event_time_label(item: Mapping[str, Any]) -> str | None:
    raw = _coalesce(
        item.get("event_time"),
        item.get("updated_at"),
        item.get("created_at"),
        item.get("ingest_time"),
    )
    text = _clean_value(raw)
    if not text or "<" in text or ">" in text:
        return None
    return text


def _repair_placeholder_text(
    value: Any,
    *,
    item: Mapping[str, Any],
    payload: Mapping[str, Any],
) -> str | None:
    """Replace historical PII placeholders with nearby real metadata.

    Older atoms were materialized before the PII entity allowlist was narrowed,
    so useful engineering text can contain ``<ORGANIZATION>`` or
    ``<DATE_TIME>``. We cannot mutate audit data here, but we can make the read
    projection useful by substituting repo/owner/time metadata when present and
    dropping any placeholders we cannot repair.
    """
    text = _clean_value(value)
    if text is None:
        return None
    if "<" not in text or ">" not in text:
        return text

    context = _context_label(item, payload)
    if context:
        text = text.replace("<ORGANIZATION>", context)

    event_time = _event_time_label(item)
    if event_time:
        text = re.sub(r"\s+at\s+<DATE_TIME>(?:\s+at\s+<DATE_TIME>)+", f" at {event_time}", text)
        text = text.replace("<DATE_TIME>", event_time)

    # If no replacement was available, remove only the placeholder token and
    # normalize whitespace/punctuation so users don't see internal redaction
    # markers in the dashboard.
    text = _PLACEHOLDER_RE.sub("", text)
    text = re.sub(r"\s{2,}", " ", text)
    text = re.sub(r"\s+([,.;:])", r"\1", text)
    text = text.replace("for ---", "---").strip()
    return text or None


def _extract_payload(item: Mapping[str, Any]) -> dict[str, Any]:
    payload = item.get("payload")
    if isinstance(payload, dict):
        return payload
    if isinstance(payload, str):
        import json

        try:
            decoded = json.loads(payload)
            return decoded if isinstance(decoded, dict) else {}
        except json.JSONDecodeError:
            return {}
    return {}


def _short_id(change_id: str) -> str:
    if not change_id:
        return ""
    return change_id[-6:]


def display_for_change(item: Mapping[str, Any]) -> dict[str, Any]:
    """Build the user-facing ``display`` block for a single Change atom.

    Always returns the same keys so the UI/MCP doesn't have to guard for
    missing fields. Values fall back gracefully when source data is sparse.
    """
    payload = _extract_payload(item)
    change_id = str(_coalesce(item.get("id"), payload.get("change_id")) or "")

    pr_number_raw = _coalesce(payload.get("pr_number"), item.get("pr_number"))
    try:
        pr_number: int | None = (
            int(pr_number_raw) if pr_number_raw is not None else None
        )
    except (TypeError, ValueError):
        pr_number = None

    repo_name = _clean_value(_coalesce(
        payload.get("repo_name"),
        payload.get("repo"),
        item.get("repo_name"),
    ))
    repo_url = _clean_value(_coalesce(
        payload.get("repo_url"),
        payload.get("repository_url"),
        item.get("repo_url"),
    ))
    branch = _clean_value(_coalesce(
        payload.get("branch"),
        payload.get("source_branch"),
        item.get("branch"),
    ))
    owner = _clean_value(_coalesce(
        payload.get("primary_owner"),
        payload.get("owner"),
        payload.get("author"),
        payload.get("actor"),
        item.get("owner"),
        item.get("author"),
    ))

    title = _repair_placeholder_text(_coalesce(
        payload.get("title"),
        payload.get("display_title"),
        item.get("title"),
    ), item=item, payload=payload)

    pr_url: str | None = None
    if pr_number and repo_url:
        pr_url = f"{str(repo_url).rstrip('/')}/pull/{pr_number}"
    elif pr_number and repo_name and "/" in str(repo_name):
        pr_url = f"https://github.com/{repo_name}/pull/{pr_number}"

    # Headline: prefer "PR #N · repo" → falls back to title → repo · branch
    if pr_number and repo_name:
        headline = f"PR #{pr_number} · {repo_name}"
    elif pr_number:
        headline = f"PR #{pr_number}"
    elif title:
        headline = title
    elif repo_name and branch:
        headline = f"{repo_name} · {branch}"
    else:
        headline = "(untitled change)"

    display_title = title or headline

    return {
        "headline": headline,
        "title": display_title,
        "pr_number": pr_number,
        "pr_url": pr_url,
        "repo": repo_name,
        "branch": branch,
        "owner": owner,
        "short_id": _short_id(change_id),
    }


def attach_display(item: dict[str, Any]) -> dict[str, Any]:
    """Mutating-safe wrapper: return ``item`` with a ``display`` block added.

    ``change_id`` and the raw ``payload`` are preserved untouched for
    backward-compatibility with existing clients. New clients prefer the
    ``display`` block.
    """
    item.setdefault("display", display_for_change(item))
    return item


def display_for_timeline_item(item: Mapping[str, Any]) -> dict[str, Any]:
    """Build a user-facing ``display`` block for a Change-timeline row.

    Timeline items mix decisions / code / function / review / verification /
    agent atoms. We surface the most useful one-line projection per type so
    a user sees "PR #3 · file.py", "function generate_token (line 25)" instead
    of internal atom IDs.
    """
    payload = _extract_payload(item)
    atype = (item.get("type") or "").lower()
    atom_id = str(item.get("atom_id") or item.get("id") or "")

    if atype == "decision":
        pr = payload.get("pr_number")
        repo = payload.get("repo_name") or payload.get("repo")
        title = _repair_placeholder_text(
            payload.get("title") or item.get("summary"),
            item=item,
            payload=payload,
        )
        url = payload.get("pr_url")
        if pr and repo and not url and "/" in str(repo):
            url = f"https://github.com/{repo}/pull/{pr}"
        if pr and repo:
            headline = f"PR #{pr} · {repo}"
        elif pr:
            headline = f"PR #{pr}"
        elif repo:
            headline = repo
        else:
            headline = title or atom_id
        return {
            "headline": headline,
            "title": title,
            "pr_number": pr,
            "pr_url": url,
            "repo": repo,
            "actor": payload.get("actor") or payload.get("author"),
        }

    if atype == "code":
        path = payload.get("path") or payload.get("file_path") or payload.get("file")
        return {
            "headline": path or item.get("summary") or atom_id,
            "title": path,
            "file": path,
        }

    if atype == "function":
        name = payload.get("name") or payload.get("function_name")
        path = payload.get("path") or payload.get("file_path") or payload.get("file")
        line = payload.get("line") or payload.get("start_line") or payload.get("line_number")
        bits: list[str] = []
        if name:
            bits.append(name)
        if path:
            bits.append(f"({path})")
        if line:
            bits.append(f"line {line}")
        return {
            "headline": " ".join(bits) or item.get("summary") or atom_id,
            "title": name,
            "file": path,
            "line": line,
        }

    if atype in {"review", "verification"}:
        verdict = payload.get("verdict") or payload.get("decision")
        score = payload.get("score") or item.get("score")
        action = _repair_placeholder_text(
            payload.get("proposed_action_summary")
            or payload.get("summary")
            or item.get("summary")
            or payload.get("title"),
            item=item,
            payload=payload,
        )
        parts: list[str] = [atype]
        if verdict:
            parts.append(str(verdict))
        if score is not None:
            try:
                parts.append(f"({float(score):.2f})")
            except (TypeError, ValueError):
                pass
        headline = " ".join(parts)
        if action:
            headline = f"{headline} — {action}"
        return {
            "headline": headline,
            "title": action or atype,
            "verdict": verdict,
            "score": score,
            "reviewer": payload.get("reviewer") or payload.get("actor"),
        }

    if atype == "agent":
        kind = payload.get("kind") or payload.get("agent_id")
        version = payload.get("version")
        headline = f"agent: {kind}"
        if version:
            headline += f" v{version}"
        return {
            "headline": headline,
            "title": kind,
            "agent_kind": kind,
            "agent_version": version,
            "human_in_the_loop": payload.get("human_in_the_loop"),
        }

    if atype in {"policy", "policy_violation"}:
        return {
            "headline": payload.get("name") or item.get("summary") or atom_id,
            "title": payload.get("name") or item.get("summary"),
            "severity": payload.get("severity"),
        }

    if atype == "provenance":
        # Audit receipt for an action an agent took. Build a one-liner that
        # surfaces who/what without the opaque ULID.
        actor = payload.get("agent_id") or payload.get("agent_kind") or "agent"
        kind = payload.get("agent_kind")
        out_kind = payload.get("output_kind") or payload.get("retrieval_strategy")
        summary = (
            _repair_placeholder_text(
                payload.get("output_summary")
                or item.get("summary")
                or payload.get("trigger"),
                item=item,
                payload=payload,
            )
        )
        parts: list[str] = ["audit receipt"]
        who = f"{actor}" + (f" ({kind})" if kind and kind != actor else "")
        if who:
            parts.append(f"· {who}")
        if out_kind:
            parts.append(f"· {out_kind}")
        headline = " ".join(parts)
        if summary:
            headline = f"{headline} — {summary}"
        return {
            "headline": headline,
            "title": summary or out_kind or "audit receipt",
            "actor": actor,
            "agent_kind": kind,
            "verdict": payload.get("human_verdict"),
            "oversight": payload.get("oversight_model"),
        }

    # Generic fallback — never leak atom_id as the headline if a summary exists.
    generic = _repair_placeholder_text(
        item.get("summary") or payload.get("title") or payload.get("name"),
        item=item,
        payload=payload,
    )
    return {
        "headline": generic or atom_id,
        "title": generic,
    }


def attach_timeline_display(item: dict[str, Any]) -> dict[str, Any]:
    item.setdefault("display", display_for_timeline_item(item))
    return item
