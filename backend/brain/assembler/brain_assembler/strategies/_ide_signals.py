"""Auxiliary "signals" fan-out for the ``ide_guidance`` strategy.

The main pipeline returns ranked atoms; this module returns aggregate
signals that don't fit the atom shape — counts, derived risk bands,
short verdict logs, framework lists. Each signal is a dedicated
Cypher query so a slow query in one bucket cannot starve the rest.

All queries are best-effort: any exception or timeout produces an empty
result for that bucket, never a hard failure on the bundle.

Buckets produced
----------------

``prior_agent_attempts``
    Last N ``governance_trace`` atoms for the repo (or org-wide if no
    repo). Each entry: ``{atom_id, verdict, severity, summary,
    agent_kind, repo, days_ago}``. This is the single biggest "wow"
    signal: the next agent sees what previous agents tried and how
    governance ruled.

``risk_signals``
    Per-repo aggregate counts (changes_30d, threats_30d) plus a
    derived band (``low|medium|high``). Used to anchor the agent into
    a more careful posture in churny / threat-heavy areas.

``compliance_frameworks``
    Distinct ``compliance_framework`` summaries (org + global). Today
    the seeded data is OWASP Top 10 + ASVS; this bucket is the basis
    for "this org cares about: ..." in the brief, and the natural
    home for richer scope-by-path mapping once the ingestor populates
    ``scope_path_glob``.

``dep_advisories``
    Per-repo dependency atoms joined to any ``INTRODUCES_RISK``-linked
    external-intel CVE atoms (CISA KEV / EPSS). Surfaces "you're using
    requests==2.5.0 and there's a known-exploited CVE for it" before
    the agent ships a vulnerable upgrade.

``code_owners``
    ``person`` / ``team`` atoms scoped to the org. Sparse today (one
    seeded PersonAtom) but the consumer code path is in place so this
    lights up the moment a CODEOWNERS or git-blame ingestor populates
    the graph.

``recent_incidents``
    ``incident`` / ``postmortem`` / ``outage`` atoms — empty today (no
    ingestor for postmortems) but ready to surface "we had INC-456 in
    this area 3 weeks ago, root cause was X" when the data lands.

``test_coverage``
    ``test`` atoms for the repo, fuzzy-matched to the touched-file
    basenames (so editing ``auth.py`` surfaces ``tests/test_auth.py``).
    We deliberately do not require a ``TEST_COVERS`` edge here — the
    edge is a "verified linkage" signal that depends on full source-
    code ingestion which is not always present in dev. The match logic
    looks at ``t.test_file`` AND ``t.covers_json`` so a test still
    surfaces if it imports a function defined in the touched file.

``hot_paths``
    The repo's most-touched source files in the last N days, derived
    from ChangeAtom/CodeAtom counts. Acts as a lightweight stand-in
    for "what does this codebase actually look like?" — analogous to
    "team idioms" but built from existing data only.
"""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from typing import Any, Optional

from brain_assembler.clients import neo4j

# Tight per-query timeout. Signals run in parallel with the main
# pipeline, so we want them to fail fast rather than block the bundle.
_SIGNAL_QUERY_TIMEOUT_S = 0.6


def _days_ago(event_time: Any, now: datetime) -> Optional[int]:
    """Return whole days between ``event_time`` and ``now`` (UTC)."""
    if event_time is None:
        return None
    if isinstance(event_time, str):
        try:
            event_time = datetime.fromisoformat(event_time.replace("Z", "+00:00"))
        except Exception:
            return None
    if not isinstance(event_time, datetime):
        try:
            event_time = event_time.to_native()  # neo4j DateTime
        except Exception:
            return None
    if event_time.tzinfo is None:
        event_time = event_time.replace(tzinfo=UTC)
    delta = now - event_time
    return max(0, int(delta.total_seconds() // 86400))


def _risk_band(changes: int, threats: int) -> str:
    """Crude band — tuned for the demo data. Refine once we have a
    historical distribution to anchor against."""
    if threats >= 5 or changes >= 10:
        return "high"
    if threats >= 1 or changes >= 3:
        return "medium"
    return "low"


async def _fetch_prior_agent_attempts(
    *, org_id: int, repo: Optional[str], limit: int = 6
) -> list[dict[str, Any]]:
    client = await neo4j()
    repo_value = (repo or "").strip()
    repo_short = repo_value.split("/", 1)[-1] if "/" in repo_value else repo_value

    # Severity-weighted ordering: BLOCK / flagged / fail and high-severity
    # entries float to the top regardless of recency, so the agent sees
    # the *interesting* prior verdicts (the ones it should learn from)
    # instead of the long tail of "warn / Action permitted" stamps.
    #
    # Repo scope is applied as a *boost* rather than a hard filter — in
    # practice the most-flagged atoms (SQLi / pickle / MD5) live in
    # neighbouring repos in the same org, and an agent working on
    # brain-payment-api benefits enormously from seeing them. The boost
    # still keeps repo-local entries on top when they exist.
    rows = await client.read(
        """
        MATCH (n:Atom {type:'governance_trace'})
        WHERE n.org_id IN [0, $org_id]
          AND n.superseded_by IS NULL
          AND coalesce(n.summary, '') <> ''
          AND NOT toLower(coalesce(n.summary, '')) STARTS WITH 'action permitted'
          AND toLower(coalesce(n.summary, '')) <> 'no_policy_violation'
        WITH n,
             CASE toLower(coalesce(n.verdict, ''))
               WHEN 'block'           THEN 5
               WHEN 'fail'            THEN 5
               WHEN 'flagged'         THEN 4
               WHEN 'review_required' THEN 3
               WHEN 'pass'            THEN 2
               WHEN 'warn'            THEN 1
               ELSE 0
             END AS verdict_weight,
             CASE toLower(coalesce(n.severity, ''))
               WHEN 'critical' THEN 4
               WHEN 'high'     THEN 3
               WHEN 'medium'   THEN 2
               WHEN 'low'      THEN 1
               ELSE 0
             END AS sev_weight,
             CASE WHEN
               $repo_value <> '' AND (
                 coalesce(n.repo, '') = $repo_value
                 OR coalesce(n.repo, '') CONTAINS $repo_short
               )
             THEN 3 ELSE 0 END AS repo_boost
        RETURN n.id AS id,
               coalesce(n.verdict, 'unknown') AS verdict,
               coalesce(n.severity, 'info')   AS severity,
               coalesce(n.summary, n.description, '') AS summary,
               coalesce(n.repo, '')           AS repo,
               coalesce(n.agent_kind, '')     AS agent_kind,
               n.event_time                   AS event_time,
               verdict_weight + sev_weight + repo_boost AS rank_score
        ORDER BY rank_score DESC, n.event_time DESC
        LIMIT $limit
        """,
        {
            "org_id": org_id,
            "repo_value": repo_value,
            "repo_short": repo_short,
            "limit": limit,
        },
    )
    now = datetime.now(UTC)
    out: list[dict[str, Any]] = []
    for r in rows:
        summary = (r.get("summary") or "").strip()
        if not summary:
            continue
        out.append(
            {
                "atom_id": r.get("id"),
                "verdict": r.get("verdict"),
                "severity": r.get("severity"),
                "summary": summary[:240],
                "repo": r.get("repo") or None,
                "agent_kind": r.get("agent_kind") or None,
                "days_ago": _days_ago(r.get("event_time"), now),
            }
        )
    return out


async def _fetch_risk_signals(
    *, org_id: int, repo: Optional[str]
) -> dict[str, Any]:
    client = await neo4j()
    repo_value = (repo or "").strip()

    # Recent ChangeAtoms scoped by repo (when known) or org-wide.
    rows_changes = await client.read(
        """
        MATCH (c:ChangeAtom)
        WHERE c.org_id IN [0, $org_id]
          AND c.superseded_by IS NULL
          AND ($repo_value = '' OR c.repo = $repo_value)
          AND c.event_time >= datetime() - duration({days: 30})
        RETURN count(c) AS changes_30d
        """,
        {"org_id": org_id, "repo_value": repo_value},
    )
    changes_30d = int(rows_changes[0]["changes_30d"]) if rows_changes else 0

    # Threats don't carry ``repo`` directly; we join via ``change_id``
    # when a repo is provided so the band reflects that repo's exposure.
    if repo_value:
        rows_threats = await client.read(
            """
            MATCH (t:ThreatAtom)
            WHERE t.org_id IN [0, $org_id]
              AND t.superseded_by IS NULL
              AND t.event_time >= datetime() - duration({days: 30})
              AND EXISTS {
                MATCH (c:ChangeAtom {id: t.change_id})
                WHERE c.repo = $repo_value
              }
            RETURN count(t) AS threats_30d
            """,
            {"org_id": org_id, "repo_value": repo_value},
        )
    else:
        rows_threats = await client.read(
            """
            MATCH (t:ThreatAtom)
            WHERE t.org_id IN [0, $org_id]
              AND t.superseded_by IS NULL
              AND t.event_time >= datetime() - duration({days: 30})
            RETURN count(t) AS threats_30d
            """,
            {"org_id": org_id},
        )
    threats_30d = int(rows_threats[0]["threats_30d"]) if rows_threats else 0

    return {
        "scope": "repo" if repo_value else "org",
        "repo": repo_value or None,
        "window_days": 30,
        "changes_30d": changes_30d,
        "threats_30d": threats_30d,
        "band": _risk_band(changes_30d, threats_30d),
    }


async def _fetch_dep_advisories(
    *, org_id: int, repo: Optional[str], limit: int = 12
) -> list[dict[str, Any]]:
    """Pull repo-scoped ``dependency`` atoms with any linked CVE risks.

    Joins via ``INTRODUCES_RISK`` to ExternalIntel / KEV / EPSS atoms.
    Packages with no linked risk still show up so the agent has visible
    inventory of "what this repo depends on" — but the ``advisories``
    list will be empty for those, which the renderer can use to mark
    them as 'no known issues' rather than ignoring them.
    """
    client = await neo4j()
    repo_value = (repo or "").strip()
    repo_short = repo_value.split("/", 1)[-1] if "/" in repo_value else repo_value

    rows = await client.read(
        """
        MATCH (d:Atom {type:'dependency'})
        WHERE d.org_id IN [0, $org_id]
          AND d.superseded_by IS NULL
          AND (
            $repo_value = ''
            OR d.repo = $repo_value
            OR d.repo CONTAINS $repo_short
          )
        OPTIONAL MATCH (d)-[:INTRODUCES_RISK]->(risk:Atom)
        WITH d, collect(DISTINCT {
              atom_id: risk.id,
              summary: coalesce(risk.summary, risk.title, ''),
              severity: coalesce(risk.severity, '')
        }) AS advisories
        RETURN
            d.id                                AS atom_id,
            coalesce(d.display_name, d.name, '') AS package,
            coalesce(d.version, '')             AS version,
            coalesce(d.ecosystem, '')           AS ecosystem,
            coalesce(d.repo, '')                AS repo,
            coalesce(d.known_cves_json, '[]')   AS known_cves_json,
            [a IN advisories WHERE a.atom_id IS NOT NULL][0..3] AS advisories
        ORDER BY size([a IN advisories WHERE a.atom_id IS NOT NULL]) DESC,
                 d.event_time DESC
        LIMIT $limit
        """,
        {
            "org_id": org_id,
            "repo_value": repo_value,
            "repo_short": repo_short,
            "limit": limit,
        },
    )
    out: list[dict[str, Any]] = []
    for r in rows:
        package = (r.get("package") or "").strip()
        if not package:
            continue
        out.append(
            {
                "atom_id": r.get("atom_id"),
                "package": package,
                "version": r.get("version") or None,
                "ecosystem": r.get("ecosystem") or None,
                "repo": r.get("repo") or None,
                "known_cves_json": r.get("known_cves_json") or "[]",
                "advisories": r.get("advisories") or [],
            }
        )
    return out


async def _fetch_code_owners(
    *, org_id: int, limit: int = 8
) -> list[dict[str, Any]]:
    """Best-effort owners list (Person / Team atoms in the org).

    Today the seeded data is sparse; we surface whatever exists so the
    agent at least sees who Brain knows about, and the consumer path is
    in place for future enrichment.
    """
    client = await neo4j()
    rows = await client.read(
        """
        MATCH (p:Atom)
        WHERE p.type IN ['person', 'team']
          AND p.org_id IN [0, $org_id]
          AND p.superseded_by IS NULL
        RETURN
            p.id                                       AS atom_id,
            coalesce(p.display_name, p.name, p.summary, p.id) AS name,
            p.type                                     AS kind
        ORDER BY p.event_time DESC
        LIMIT $limit
        """,
        {"org_id": org_id, "limit": limit},
    )
    out: list[dict[str, Any]] = []
    for r in rows:
        name = (r.get("name") or "").strip()
        if not name:
            continue
        out.append(
            {
                "atom_id": r.get("atom_id"),
                "name": name,
                "kind": r.get("kind") or "person",
            }
        )
    return out


async def _fetch_recent_incidents(
    *, org_id: int, repo: Optional[str], limit: int = 5
) -> list[dict[str, Any]]:
    """Recent incident / postmortem / outage atoms.

    No ingestor populates these today — query is in place so the
    behaviour is correct (empty list, brief skips section) and lights
    up the moment a postmortem ingestor lands.
    """
    client = await neo4j()
    repo_value = (repo or "").strip()
    repo_short = repo_value.split("/", 1)[-1] if "/" in repo_value else repo_value

    rows = await client.read(
        """
        MATCH (n:Atom)
        WHERE n.type IN ['incident', 'postmortem', 'outage']
          AND n.org_id IN [0, $org_id]
          AND n.superseded_by IS NULL
          AND (
            $repo_value = ''
            OR coalesce(n.repo, '') = $repo_value
            OR coalesce(n.repo, '') CONTAINS $repo_short
          )
        RETURN
            n.id                                AS atom_id,
            coalesce(n.summary, n.title, '')    AS summary,
            coalesce(n.severity, '')            AS severity,
            n.event_time                        AS event_time
        ORDER BY n.event_time DESC
        LIMIT $limit
        """,
        {
            "org_id": org_id,
            "repo_value": repo_value,
            "repo_short": repo_short,
            "limit": limit,
        },
    )
    now = datetime.now(UTC)
    out: list[dict[str, Any]] = []
    for r in rows:
        summary = (r.get("summary") or "").strip()
        if not summary:
            continue
        out.append(
            {
                "atom_id": r.get("atom_id"),
                "summary": summary[:240],
                "severity": r.get("severity") or None,
                "days_ago": _days_ago(r.get("event_time"), now),
            }
        )
    return out


async def _fetch_test_coverage(
    *,
    org_id: int,
    repo: Optional[str],
    files: list[str],
    limit: int = 12,
) -> list[dict[str, Any]]:
    """Surface tests relevant to the touched-file set.

    Strategy: pull TestAtoms for the repo, then in Cypher fuzzy-match
    against ``test_file`` or ``covers_json`` using a case-insensitive
    regex built from the touched-file basenames (extensions stripped).
    Falls back to "any test in this repo" when no files are provided
    so the agent at least sees the project's overall test surface.
    """
    if not files and not repo:
        return []
    client = await neo4j()
    repo_value = (repo or "").strip()
    repo_short = repo_value.split("/", 1)[-1] if "/" in repo_value else repo_value

    # Build a regex like ``(?i).*(auth|session).*`` from basenames.
    import re as _re

    cleaned: list[str] = []
    for f in files or []:
        if not isinstance(f, str) or not f.strip():
            continue
        base = f.strip().split("/")[-1]
        for ext in (".py", ".js", ".ts", ".tsx", ".jsx", ".go", ".rb"):
            if base.endswith(ext):
                base = base[: -len(ext)]
                break
        if base and base.lower() not in {"index", "main"}:
            cleaned.append(_re.escape(base))
    pattern = f"(?i).*({'|'.join(cleaned)}).*" if cleaned else ""

    rows = await client.read(
        """
        MATCH (t:Atom {type:'test'})
        WHERE t.org_id IN [0, $org_id]
          AND t.superseded_by IS NULL
          AND (
            $repo_value = ''
            OR t.repo = $repo_value
            OR t.repo CONTAINS $repo_short
          )
          AND (
            $pattern = ''
            OR t.test_file =~ $pattern
            OR coalesce(t.covers_json, '') =~ $pattern
          )
        RETURN
            t.id                                AS atom_id,
            coalesce(t.test_name, '')           AS test_name,
            coalesce(t.test_file, '')           AS test_file,
            coalesce(t.covers_json, '[]')       AS covers_json,
            coalesce(t.line_start, 0)           AS line_start,
            coalesce(t.repo, '')                AS repo
        ORDER BY t.test_file, t.line_start
        LIMIT $limit
        """,
        {
            "org_id": org_id,
            "repo_value": repo_value,
            "repo_short": repo_short,
            "pattern": pattern,
            "limit": limit,
        },
    )
    out: list[dict[str, Any]] = []
    for r in rows:
        name = (r.get("test_name") or "").strip()
        if not name:
            continue
        out.append(
            {
                "atom_id": r.get("atom_id"),
                "test_name": name,
                "test_file": r.get("test_file") or None,
                "covers_json": r.get("covers_json") or "[]",
                "line_start": int(r.get("line_start") or 0),
                "repo": r.get("repo") or None,
            }
        )
    return out


async def _fetch_hot_paths(
    *, org_id: int, repo: Optional[str], limit: int = 6
) -> list[dict[str, Any]]:
    """Repo's "hot" source files — proxy for "team idioms".

    Combines two signals:

    * ``func_count`` — number of FunctionAtoms whose id contains the
      file's path-as-slug. A high func_count means the file is the
      densest part of the codebase, which in practice tracks where the
      team spends the most engineering time.
    * ``change_touches`` — number of ChangeAtoms whose
      ``files_touched_json`` mentions the file in the last 90 days.
      Sparse today (most demo repos haven't had ChangeAtoms ingested
      with file lists populated) but the signal lights up automatically
      when ingestion catches up.

    Tests / lockfiles / autogen files are filtered out — the bucket is
    meant to surface "where the team writes interesting code".
    Returns ``[]`` when no repo is provided to avoid cross-repo noise.
    """
    if not repo:
        return []
    client = await neo4j()
    repo_value = repo.strip()
    repo_short = (
        repo_value.split("/", 1)[-1] if "/" in repo_value else repo_value
    )

    rows = await client.read(
        """
        MATCH (c:CodeAtom)
        WHERE c.org_id IN [0, $org_id]
          AND c.superseded_by IS NULL
          AND c.id CONTAINS $repo_short
          AND coalesce(c.path, '') <> ''
          AND NOT c.path STARTS WITH 'tests/'
          AND NOT c.path CONTAINS '/test_'
          AND NOT c.path STARTS WITH 'test_'
          AND NOT c.path CONTAINS '__pycache__'
        WITH DISTINCT c.path AS path, replace(c.path, '/', '_') AS slug
        OPTIONAL MATCH (f:Atom {type:'function'})
          WHERE f.org_id IN [0, $org_id]
            AND f.superseded_by IS NULL
            AND f.id CONTAINS slug
        WITH path, count(f) AS func_count
        OPTIONAL MATCH (ch:ChangeAtom)
          WHERE ch.org_id IN [0, $org_id]
            AND ch.superseded_by IS NULL
            AND coalesce(ch.repo, '') = $repo_value
            AND ch.event_time >= datetime() - duration({days: 90})
            AND coalesce(ch.files_touched_json, '') CONTAINS path
        WITH path, func_count, count(ch) AS change_touches
        WHERE func_count > 0 OR change_touches > 0
        ORDER BY (func_count + change_touches * 2) DESC, path
        LIMIT $limit
        RETURN path AS file, func_count, change_touches
        """,
        {
            "org_id": org_id,
            "repo_value": repo_value,
            "repo_short": repo_short,
            "limit": limit,
        },
    )
    out: list[dict[str, Any]] = []
    for r in rows:
        file = (r.get("file") or "").strip()
        if not file:
            continue
        out.append(
            {
                "file": file,
                "func_count": int(r.get("func_count") or 0),
                "touches_90d": int(r.get("change_touches") or 0),
            }
        )
    return out


async def _fetch_compliance_frameworks(*, org_id: int) -> list[str]:
    client = await neo4j()
    rows = await client.read(
        """
        MATCH (n:Atom {type:'compliance_framework'})
        WHERE n.org_id IN [0, $org_id]
          AND n.superseded_by IS NULL
        RETURN DISTINCT
            coalesce(n.summary, n.description, n.id) AS name,
            coalesce(n.severity, '') AS severity
        ORDER BY name
        LIMIT 24
        """,
        {"org_id": org_id},
    )
    return [
        r["name"]
        for r in rows
        if r.get("name") and isinstance(r["name"], str) and r["name"].strip()
    ]


async def collect_signals(
    *, org_id: int, repo: Optional[str], files: Optional[list[str]] = None
) -> dict[str, Any]:
    """Run all signal queries in parallel; never raise.

    Returns the empty / zero-state for any bucket whose query failed,
    so the caller can always include a complete "signals" section in
    the response without conditional logic.
    """

    async def _safely(coro, default):
        try:
            return await asyncio.wait_for(coro, timeout=_SIGNAL_QUERY_TIMEOUT_S)
        except (asyncio.TimeoutError, Exception):  # noqa: BLE001 — best-effort
            return default

    (
        prior_attempts,
        risk,
        frameworks,
        dep_advisories,
        code_owners,
        recent_incidents,
        test_coverage,
        hot_paths,
    ) = await asyncio.gather(
        _safely(_fetch_prior_agent_attempts(org_id=org_id, repo=repo), []),
        _safely(
            _fetch_risk_signals(org_id=org_id, repo=repo),
            {
                "scope": "repo" if repo else "org",
                "repo": repo or None,
                "window_days": 30,
                "changes_30d": 0,
                "threats_30d": 0,
                "band": "low",
            },
        ),
        _safely(_fetch_compliance_frameworks(org_id=org_id), []),
        _safely(_fetch_dep_advisories(org_id=org_id, repo=repo), []),
        _safely(_fetch_code_owners(org_id=org_id), []),
        _safely(_fetch_recent_incidents(org_id=org_id, repo=repo), []),
        _safely(
            _fetch_test_coverage(org_id=org_id, repo=repo, files=files or []),
            [],
        ),
        _safely(_fetch_hot_paths(org_id=org_id, repo=repo), []),
    )
    return {
        "prior_agent_attempts": prior_attempts,
        "risk_signals": risk,
        "compliance_frameworks": frameworks,
        "dep_advisories": dep_advisories,
        "code_owners": code_owners,
        "recent_incidents": recent_incidents,
        "test_coverage": test_coverage,
        "hot_paths": hot_paths,
    }
