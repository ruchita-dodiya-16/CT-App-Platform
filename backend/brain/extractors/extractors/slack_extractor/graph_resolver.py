"""Resolve extracted Slack references to a change_id via Neo4j lookups.

Queries ChangeAtom nodes by PR number, branch, repo, commit SHA, or file path.
Returns the best match (change_id, confidence) or None.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass

from extractors._framework.neo4j_writer import Neo4jWriter
from extractors.slack_extractor.reference_extractor import SlackReferences

log = logging.getLogger(__name__)

_LOOKBACK_DAYS = 30


@dataclass(frozen=True)
class ChangeMatch:
    change_id: str
    confidence: float
    reason: str


async def resolve_change_id(
    *,
    writer: Neo4jWriter,
    org_id: int,
    refs: SlackReferences,
) -> tuple[str, float] | None:
    """Try to resolve references to a change_id, best match wins."""
    matches = await resolve_change_ids(writer=writer, org_id=org_id, refs=refs)
    if matches:
        best = matches[0]
        return best.change_id, best.confidence
    return None


async def resolve_change_ids(
    *,
    writer: Neo4jWriter,
    org_id: int,
    refs: SlackReferences,
) -> list[ChangeMatch]:
    """Resolve all referenced Slack artifacts to change IDs, best first."""
    if not refs.has_any:
        return []

    matches: list[ChangeMatch] = []

    # Priority 1: PR URL → exact match on repo + PR number
    if refs.pr_urls:
        matches.extend(await _match_pr_all(writer, org_id, refs.pr_urls))

    # Priority 2: PR number alone (if repo context is available from the message)
    if refs.pr_numbers and refs.repos:
        result = await _match_pr_number_with_repo(
            writer, org_id, refs.pr_numbers, refs.repos
        )
        if result:
            matches.append(ChangeMatch(result[0], result[1], "pr_number_repo"))

    # Priority 3: Branch name → match ChangeAtom.branch or head_ref
    if refs.branches:
        result = await _match_branch(writer, org_id, refs.branches)
        if result:
            matches.append(ChangeMatch(result[0], result[1], "branch"))

    # Priority 4: Commit SHA → match CodeAtom or ChangeAtom with commit
    if refs.commit_shas:
        result = await _match_commit(writer, org_id, refs.commit_shas)
        if result:
            matches.append(ChangeMatch(result[0], result[1], "commit"))

    # Priority 5: File path → soft match via ChangeAtom file lists
    if refs.file_paths:
        result = await _match_file_path(writer, org_id, refs.file_paths)
        if result:
            matches.append(ChangeMatch(result[0], result[1], "file_path"))

    # Priority 6: PR number without repo context (lower confidence)
    if refs.pr_numbers:
        result = await _match_pr_number_only(writer, org_id, refs.pr_numbers)
        if result:
            matches.append(ChangeMatch(result[0], result[1], "pr_number"))

    deduped: dict[str, ChangeMatch] = {}
    for match in matches:
        existing = deduped.get(match.change_id)
        if existing is None or match.confidence > existing.confidence:
            deduped[match.change_id] = match
    return sorted(deduped.values(), key=lambda m: m.confidence, reverse=True)


async def _match_pr(
    writer: Neo4jWriter,
    org_id: int,
    pr_urls: list[dict[str, str]],
) -> tuple[str, float] | None:
    """Match by repo + PR number from a full URL — highest confidence."""
    matches = await _match_pr_all(writer, org_id, pr_urls)
    if matches:
        return matches[0].change_id, matches[0].confidence
    return None


async def _match_pr_all(
    writer: Neo4jWriter,
    org_id: int,
    pr_urls: list[dict[str, str]],
) -> list[ChangeMatch]:
    """Match every PR URL against Change plus PR-derived atoms."""
    matches: list[ChangeMatch] = []
    for pr in pr_urls:
        repo = pr["repo"]
        pr_num = int(pr["pr_number"])
        cypher = """
        MATCH (n:Atom)
        WHERE n.org_id = $org_id
          AND n.superseded_by IS NULL
          AND n.type IN ['change', 'decision', 'review', 'merge']
          AND n.event_time >= datetime() - duration({days: $days})
        WITH n, apoc.convert.fromJsonMap(coalesce(n.payload, '{}')) AS pl
        WHERE (pl.repo = $repo OR pl.full_name = $repo)
          AND toInteger(pl.pr_number) = $pr_num
        OPTIONAL MATCH (parent:Atom {id: n.change_id, org_id: $org_id, type: 'change'})
        OPTIONAL MATCH (linked:Atom {org_id: $org_id, type: 'change'})-[:HAS_DECISION|HAS_REVIEW]->(n)
        WITH coalesce(CASE WHEN n.type = 'change' THEN n END, parent, linked) AS c, n
        WHERE c IS NOT NULL
        RETURN DISTINCT c.id AS change_id, n.type AS matched_type
        ORDER BY CASE n.type WHEN 'change' THEN 0 WHEN 'decision' THEN 1 ELSE 2 END
        """
        async with writer.driver.session() as session:
            result = await session.run(
                cypher, {"org_id": org_id, "repo": repo, "pr_num": pr_num, "days": _LOOKBACK_DAYS}
            )
            rows = [dict(record) async for record in result]
        for row in rows:
            log.info("resolved_via_pr_url", repo=repo, pr=pr_num, cid=row["change_id"])
            matches.append(ChangeMatch(row["change_id"], 0.95, "pr_url"))
    return matches


async def _match_pr_number_with_repo(
    writer: Neo4jWriter,
    org_id: int,
    pr_numbers: list[int],
    repos: list[str],
) -> tuple[str, float] | None:
    pr_refs = [
        {"repo": repo, "pr_number": str(pr_number)}
        for repo in repos
        for pr_number in pr_numbers
    ]
    matches = await _match_pr_all(writer, org_id, pr_refs)
    if matches:
        log.info("resolved_via_pr_num_repo", cid=matches[0].change_id)
        return matches[0].change_id, 0.90
    return None


async def _match_branch(
    writer: Neo4jWriter,
    org_id: int,
    branches: list[str],
) -> tuple[str, float] | None:
    cypher = """
    MATCH (c:ChangeAtom)
    WHERE c.org_id = $org_id
      AND c.superseded_by IS NULL
      AND c.event_time >= datetime() - duration({days: $days})
    WITH c, apoc.convert.fromJsonMap(coalesce(c.payload, '{}')) AS pl
    WHERE pl.head_ref IN $branches
       OR pl.branch IN $branches
       OR pl.source_branch IN $branches
    RETURN c.id AS change_id
    ORDER BY c.event_time DESC LIMIT 1
    """
    async with writer.driver.session() as session:
        result = await session.run(
            cypher, {"org_id": org_id, "branches": branches, "days": _LOOKBACK_DAYS}
        )
        row = await result.single()
    if row:
        log.info("resolved_via_branch", cid=row["change_id"])
        return row["change_id"], 0.80
    return None


async def _match_commit(
    writer: Neo4jWriter,
    org_id: int,
    shas: list[str],
) -> tuple[str, float] | None:
    cypher = """
    MATCH (c:ChangeAtom)
    WHERE c.org_id = $org_id
      AND c.superseded_by IS NULL
      AND c.event_time >= datetime() - duration({days: $days})
    WITH c, apoc.convert.fromJsonMap(coalesce(c.payload, '{}')) AS pl
    WHERE pl.head_sha IN $shas
       OR pl.merge_commit_sha IN $shas
    RETURN c.id AS change_id
    ORDER BY c.event_time DESC LIMIT 1
    """
    async with writer.driver.session() as session:
        result = await session.run(
            cypher, {"org_id": org_id, "shas": shas, "days": _LOOKBACK_DAYS}
        )
        row = await result.single()
    if row:
        log.info("resolved_via_commit", cid=row["change_id"])
        return row["change_id"], 0.85
    return None


async def _match_file_path(
    writer: Neo4jWriter,
    org_id: int,
    paths: list[str],
) -> tuple[str, float] | None:
    """Soft match — find recent changes touching similar paths."""
    cypher = """
    MATCH (c:ChangeAtom)
    WHERE c.org_id = $org_id
      AND c.superseded_by IS NULL
      AND c.event_time >= datetime() - duration({days: $days})
    WITH c, apoc.convert.fromJsonMap(coalesce(c.payload, '{}')) AS pl
    WITH c, coalesce(pl.affected_paths, []) AS ap
    UNWIND $paths AS p
    WITH c, p, size([x IN ap WHERE x CONTAINS p OR p CONTAINS x]) AS hits
    WITH c, sum(hits) AS total_hits
    WHERE total_hits > 0
    RETURN c.id AS change_id, total_hits
    ORDER BY total_hits DESC, c.event_time DESC LIMIT 1
    """
    async with writer.driver.session() as session:
        result = await session.run(
            cypher, {"org_id": org_id, "paths": paths, "days": _LOOKBACK_DAYS}
        )
        row = await result.single()
    if row:
        log.info("resolved_via_file_path", cid=row["change_id"])
        return row["change_id"], min(0.65, 0.4 + row["total_hits"] * 0.1)
    return None


async def _match_pr_number_only(
    writer: Neo4jWriter,
    org_id: int,
    pr_numbers: list[int],
) -> tuple[str, float] | None:
    """Match by PR number without repo — lower confidence since ambiguous."""
    cypher = """
    MATCH (c:ChangeAtom)
    WHERE c.org_id = $org_id
      AND c.superseded_by IS NULL
      AND c.event_time >= datetime() - duration({days: $days})
    WITH c, apoc.convert.fromJsonMap(coalesce(c.payload, '{}')) AS pl
    WHERE toInteger(pl.pr_number) IN $pr_nums
    RETURN c.id AS change_id
    ORDER BY c.event_time DESC LIMIT 1
    """
    async with writer.driver.session() as session:
        result = await session.run(
            cypher, {"org_id": org_id, "pr_nums": pr_numbers, "days": _LOOKBACK_DAYS}
        )
        row = await result.single()
    if row:
        log.info("resolved_via_pr_num_only", cid=row["change_id"])
        return row["change_id"], 0.70
    return None
