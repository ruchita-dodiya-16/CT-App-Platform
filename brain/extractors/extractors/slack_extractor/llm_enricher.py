"""LLM-powered enrichment for Slack messages.

Uses the brain-critic model via LiteLLM proxy to extract structured entities
from engineering-relevant messages that regex alone can't fully parse.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import Any

import structlog

from extractors._framework.llm_client import get_llm
from extractors._framework.neo4j_writer import Neo4jWriter
from extractors.slack_extractor.reference_extractor import SlackReferences

_log = structlog.get_logger("brain_extractors.slack.llm")

_ENGINEERING_SIGNALS = re.compile(
    r"\b(?:merge|deploy|branch|PR|pull\s*request|MR|commit|push(?:ed)?|"
    r"review|fix(?:ed)?|release|broke|revert(?:ed)?|block(?:ed)?|"
    r"hotfix|rollback|ship(?:ped)?|LGTM|PTAL|WIP|RFC|"
    r"staging|production|main|master|develop|"
    r"bug|issue|ticket|sprint|epic|story|"
    r"CI|CD|pipeline|build|test(?:s|ing)?|"
    r"repo|repository|codebase|"
    r"approve[ds]?|cherry.?pick|rebase|squash)\b",
    re.IGNORECASE,
)

_MIN_MESSAGE_LENGTH = 15


@dataclass
class LLMEnrichment:
    """Result from LLM-based entity extraction."""

    refs: SlackReferences
    intent: str = ""
    related_change_summary: str = ""
    engineering_relevance: float = 0.0
    people: list[str] = field(default_factory=list)
    services: list[str] = field(default_factory=list)


def should_invoke_llm(
    text: str,
    regex_refs: SlackReferences,
    resolved_change_id: str | None,
    resolve_confidence: float,
) -> bool:
    """Decide whether the message warrants an LLM call.

    Returns True when:
      - Regex found refs but graph couldn't resolve a change_id
      - Message has engineering signals but regex found nothing
    Returns False when:
      - Message is too short or empty
      - Regex+graph already resolved with high confidence
    """
    if not text or len(text.strip()) < _MIN_MESSAGE_LENGTH:
        return False

    if resolved_change_id and resolve_confidence >= 0.85:
        return False

    if regex_refs.has_any and not resolved_change_id:
        return True

    if not regex_refs.has_any and _ENGINEERING_SIGNALS.search(text):
        return True

    return False


async def fetch_graph_context(
    writer: Neo4jWriter,
    org_id: int,
) -> list[dict[str, Any]]:
    """Pre-fetch recent active changes to ground the LLM's reasoning."""
    cypher = """
    MATCH (c:ChangeAtom)
    WHERE c.org_id = $org_id
      AND c.superseded_by IS NULL
      AND c.event_time >= datetime() - duration({days: 14})
    WITH c, apoc.convert.fromJsonMap(coalesce(c.payload, '{}')) AS pl
    RETURN pl.head_ref AS branch,
           toInteger(pl.pr_number) AS pr,
           pl.repo AS repo,
           c.id AS change_id,
           pl.title AS title,
           pl.head_sha AS sha
    ORDER BY c.event_time DESC
    LIMIT 50
    """
    async with writer.driver.session() as session:
        result = await session.run(cypher, {"org_id": org_id})
        return [dict(r) async for r in result]


_SYSTEM_PROMPT = """\
You are an engineering context extractor. Given a Slack message from an \
engineering team, extract structured entities and determine intent.

You MUST respond with valid JSON only — no markdown, no explanation.

Output schema:
{
  "entities": {
    "pr_numbers": [int],
    "repos": ["org/repo"],
    "branches": ["branch-name"],
    "commit_shas": ["hex"],
    "file_paths": ["path/to/file.ext"],
    "people": ["person name or handle"],
    "services": ["service-name"],
    "tickets": ["PROJ-123"]
  },
  "intent": "one of: review_request, status_update, bug_report, deployment, \
discussion, question, announcement, blocker, other",
  "related_change_summary": "One sentence summarizing what change this \
message relates to",
  "engineering_relevance": 0.0 to 1.0
}

Rules:
- Only extract entities you are confident about — never guess.
- For branches: use exact names from the active changes list if they match.
- For people: extract mentioned names or handles, not the message author.
- If the message is not engineering-related, set engineering_relevance < 0.3 \
and leave entities empty.
- Return ONLY the JSON object, nothing else.\
"""


def _build_user_prompt(
    text: str,
    channel: str,
    actor: str,
    graph_context: list[dict[str, Any]],
) -> str:
    parts = [f"Channel: #{channel}", f"Author: {actor}", f"Message: {text}"]

    if graph_context:
        lines = []
        for ctx in graph_context[:30]:
            bits = []
            if ctx.get("branch"):
                bits.append(f"branch={ctx['branch']}")
            if ctx.get("pr"):
                bits.append(f"PR#{ctx['pr']}")
            if ctx.get("repo"):
                bits.append(f"repo={ctx['repo']}")
            if ctx.get("title"):
                bits.append(f'"{ctx["title"]}"')
            if ctx.get("change_id"):
                bits.append(f"id={ctx['change_id']}")
            if bits:
                lines.append("  - " + ", ".join(bits))
        if lines:
            parts.append("\nActive changes (last 14 days):\n" + "\n".join(lines))

    return "\n".join(parts)


def _parse_llm_response(raw: str) -> dict[str, Any]:
    """Extract JSON from LLM response, handling markdown fences."""
    text = raw.strip()
    fence = re.search(r"```(?:json)?\s*\n?(.*?)\n?```", text, re.DOTALL)
    if fence:
        text = fence.group(1).strip()
    return json.loads(text)


def _merge_refs(
    regex_refs: SlackReferences,
    llm_entities: dict[str, Any],
) -> SlackReferences:
    """Merge LLM-extracted entities into existing regex refs. LLM adds, never removes."""
    merged = SlackReferences(
        pr_urls=list(regex_refs.pr_urls),
        pr_numbers=list(regex_refs.pr_numbers),
        repos=list(regex_refs.repos),
        branches=list(regex_refs.branches),
        commit_shas=list(regex_refs.commit_shas),
        file_paths=list(regex_refs.file_paths),
        tickets=list(regex_refs.tickets),
    )

    for n in llm_entities.get("pr_numbers") or []:
        if isinstance(n, int) and n not in merged.pr_numbers:
            merged.pr_numbers.append(n)

    for r in llm_entities.get("repos") or []:
        if isinstance(r, str) and r not in merged.repos:
            merged.repos.append(r)

    for b in llm_entities.get("branches") or []:
        if isinstance(b, str) and b not in merged.branches:
            merged.branches.append(b)

    for s in llm_entities.get("commit_shas") or []:
        if isinstance(s, str) and s not in merged.commit_shas:
            merged.commit_shas.append(s)

    for f in llm_entities.get("file_paths") or []:
        if isinstance(f, str) and f not in merged.file_paths:
            merged.file_paths.append(f)

    for t in llm_entities.get("tickets") or []:
        if isinstance(t, str) and t not in merged.tickets:
            merged.tickets.append(t)

    return merged


async def enrich_with_llm(
    *,
    text: str,
    channel: str,
    actor: str,
    writer: Neo4jWriter,
    org_id: int,
    regex_refs: SlackReferences,
) -> LLMEnrichment:
    """Call the LLM to extract entities and intent from a Slack message."""
    graph_ctx = await fetch_graph_context(writer, org_id)
    user_prompt = _build_user_prompt(text, channel, actor, graph_ctx)

    llm = await get_llm()
    raw_response = await llm.complete(
        messages=[
            {"role": "system", "content": _SYSTEM_PROMPT},
            {"role": "user", "content": user_prompt},
        ],
        max_tokens=512,
        temperature=0.0,
    )

    parsed = _parse_llm_response(raw_response)
    entities = parsed.get("entities") or {}
    merged = _merge_refs(regex_refs, entities)

    return LLMEnrichment(
        refs=merged,
        intent=parsed.get("intent", ""),
        related_change_summary=parsed.get("related_change_summary", ""),
        engineering_relevance=float(parsed.get("engineering_relevance", 0.0)),
        people=entities.get("people") or [],
        services=entities.get("services") or [],
    )
