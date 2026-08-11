"""Build plain Brain context dictionaries for AutoFix.

This module stays on the Brain bridge side of the boundary: callers get plain
dicts keyed by finding id, and no AutoFix package imports are needed here.
"""

from __future__ import annotations

import asyncio
import json
import logging
from collections.abc import Iterable, Mapping
from typing import Any

from services.brain_bridge.flags import flags
from services.brain_bridge.integrations import enrich_governance_response, search_atoms

log = logging.getLogger(__name__)

_MAX_FINDINGS = 50
_MAX_FILES = 8
_MAX_REPOS = 20
_MAX_CONTEXT_TOKENS = 950
_MAX_TEXT_CHARS = 360
_MAX_CITE_IDS = 8
_MAX_POLICIES = 2
_MAX_THREATS = 2
_MAX_PRIOR_FIXES = 3
_MIN_SEARCH_SCORE = 0.50


async def build_autofix_brain_context(
    org_id: int,
    project_id: int | str,
    findings: Iterable[Mapping[str, Any]] | None,
    repos: Iterable[Any] | None,
    jwt: str | None = None,
) -> dict[str, dict]:
    """Return per-finding Brain prompt/evidence context for AutoFix.

    The builder is default-off via ``BRAIN_AUTOFIX`` and fail-open: any Brain
    outage, timeout, or unexpected payload shape returns an empty or partial map.
    """
    if not getattr(flags, "autofix", False):
        return {}

    try:
        repo_names = _repo_names(repos)
        output: dict[str, dict] = {}
        for idx, raw_finding in enumerate(list(findings or [])[:_MAX_FINDINGS]):
            finding = _as_mapping(raw_finding)
            finding_id = _finding_id(finding, idx)
            try:
                context = await _build_one_context(
                    org_id=org_id,
                    project_id=project_id,
                    finding=finding,
                    repos=repo_names,
                    jwt=jwt,
                )
            except Exception as exc:
                log.info(
                    "brain_bridge.autofix_context_fallback",
                    extra={"finding_id": finding_id, "err": type(exc).__name__},
                )
                continue
            if context:
                output[finding_id] = context
        return output
    except Exception as exc:
        log.info(
            "brain_bridge.autofix_context_fallback",
            extra={"err": type(exc).__name__},
        )
        return {}


async def _build_one_context(
    *,
    org_id: int,
    project_id: int | str,
    finding: Mapping[str, Any],
    repos: list[str],
    jwt: str | None,
) -> dict[str, Any] | None:
    files = _finding_files(finding)
    query = _finding_query(finding, files)
    change_id = _text(finding.get("change_id") or finding.get("brain_change_id"))

    governance_task = enrich_governance_response(
        org_id=org_id,
        change_id=change_id,
        files=files,
        query=query,
        jwt=jwt,
    )
    search_task = search_atoms(
        org_id=org_id,
        project_id=project_id,
        repos=repos,
        query=query,
        atom_types=["code", "decision", "verification", "policy", "pattern", "incident"],
        limit=8,
        jwt=jwt,
    )
    governance_raw, search_raw = await asyncio.gather(
        governance_task,
        search_task,
        return_exceptions=True,
    )
    governance = governance_raw if isinstance(governance_raw, Mapping) else {}
    search = search_raw if isinstance(search_raw, Mapping) else {}
    if not _search_items(search) and repos:
        fallback_raw = await search_atoms(
            org_id=org_id,
            query=f"{query} | {' '.join(repos[:3])}",
            atom_types=["code", "decision", "verification", "policy", "pattern", "incident", "document"],
            limit=12,
            jwt=jwt,
        )
        if isinstance(fallback_raw, Mapping):
            search = fallback_raw
    if not governance and not search:
        return None

    search_items = _ranked_search_items(_search_items(search), finding=finding, files=files)
    policy_candidates = [
        *_bucket(governance, "policies", "policy"),
        *_items_by_type(search_items, "policy"),
    ]
    policies = _normalise_atoms(policy_candidates, limit=_MAX_POLICIES)
    threats = _normalise_atoms(_bucket(governance, "threats", "risks", "security"), limit=_MAX_THREATS)
    prior_fixes = _normalise_atoms(_prior_fix_items(search_items), limit=_MAX_PRIOR_FIXES)
    related_files = _related_files(governance, search_items, fallback_files=files)
    owners = _bucket(governance, "owners", "code_owners", "owner")
    incidents = _normalise_atoms(
        [*_bucket(governance, "recent_incidents", "incidents"), *_items_by_type(search_items, "incident")],
        limit=3,
    )
    dependencies = _dependencies(governance, search_items)

    prompt_context = {
        "policies": policies,
        "threats": threats,
        "prior_fixes": prior_fixes,
        "related_files": related_files,
        "guidance_summary": _guidance_summary(governance, policies, threats),
        "actionable_guidance": _actionable_guidance(
            finding=finding,
            files=files,
            policies=policies,
            threats=threats,
            prior_fixes=prior_fixes,
        ),
        "context_quality": {
            "search_items_considered": len(_search_items(search)),
            "search_items_used": len(search_items),
            "policies_used": len(policies),
            "prior_fixes_used": len(prior_fixes),
        },
    }
    evidence = {
        "has_tests": _has_tests(governance, search_items),
        "has_owner": bool(owners),
        "is_hot_path": _is_hot_path(governance, search_items),
        "recent_incidents": incidents,
        "dependencies": dependencies,
    }
    cite_atom_ids = _cite_atom_ids([*policies, *threats, *prior_fixes, *incidents])
    context = {
        "prompt_context": prompt_context,
        "evidence": evidence,
        "cite_atom_ids": cite_atom_ids,
    }
    return _trim_to_budget(context)


def _as_mapping(value: Any) -> Mapping[str, Any]:
    return value if isinstance(value, Mapping) else {}


def _finding_id(finding: Mapping[str, Any], index: int) -> str:
    return _text(
        finding.get("id")
        or finding.get("finding_id")
        or finding.get("uuid")
        or finding.get("key")
        or f"finding_{index}"
    ) or f"finding_{index}"


def _finding_files(finding: Mapping[str, Any]) -> list[str]:
    files: list[str] = []
    for key in ("file_path", "file", "path"):
        _append_text(files, finding.get(key))
    affected = finding.get("affected_files")
    if isinstance(affected, (list, tuple)):
        for item in affected:
            if isinstance(item, Mapping):
                _append_text(files, item.get("file") or item.get("path") or item.get("file_path"))
            else:
                _append_text(files, item)
    for loc in finding.get("locations") or []:
        if isinstance(loc, Mapping):
            _append_text(files, loc.get("file") or loc.get("path") or loc.get("file_path"))
    return _dedupe(files)[:_MAX_FILES]


def _finding_query(finding: Mapping[str, Any], files: list[str]) -> str:
    parts = [
        finding.get("title"),
        finding.get("name"),
        finding.get("category"),
        finding.get("severity"),
        " ".join(files),
        finding.get("description") or finding.get("threat_description"),
        finding.get("evidence"),
    ]
    categories = finding.get("categories")
    if isinstance(categories, (list, tuple)):
        parts.append(" ".join(str(item) for item in categories))
    query = " | ".join(_text(part) for part in parts if _text(part))
    return query[:2000] or "autofix finding"


def _repo_names(repos: Iterable[Any] | None) -> list[str]:
    names: list[str] = []
    for repo in repos or []:
        if isinstance(repo, Mapping):
            value = (
                repo.get("full_name")
                or repo.get("repo_full_name")
                or repo.get("repo")
                or repo.get("name")
            )
        else:
            value = repo
        _append_text(names, value)
    return _dedupe(names)[:_MAX_REPOS]


def _bucket(payload: Mapping[str, Any], *names: str) -> list[Any]:
    values: list[Any] = []
    containers: list[Mapping[str, Any]] = [payload]
    extras = payload.get("extras")
    if isinstance(extras, Mapping):
        containers.append(extras)
        for key in ("typed_bundle", "bundle"):
            nested = extras.get(key)
            if isinstance(nested, Mapping):
                containers.append(nested)
                containers.extend(value for value in nested.values() if isinstance(value, Mapping))
    containers.extend(value for value in payload.values() if isinstance(value, Mapping))
    for container in containers:
        for name in names:
            raw = container.get(name)
            if isinstance(raw, list):
                values.extend(raw)
            elif raw:
                values.append(raw)
    return values


def _search_items(payload: Mapping[str, Any]) -> list[Any]:
    items = payload.get("items") or payload.get("results") or []
    return list(items) if isinstance(items, (list, tuple)) else []


def _items_by_type(items: list[Any], atom_type: str) -> list[Any]:
    selected: list[Any] = []
    for item in items:
        data = _as_mapping(item)
        atom = _as_mapping(data.get("atom"))
        payload = _as_mapping(data.get("payload") or atom.get("payload"))
        typ = _text(
            data.get("type")
            or data.get("atom_type")
            or atom.get("type")
            or atom.get("atom_type")
            or payload.get("type")
        ).lower()
        if atom_type in typ:
            selected.append(item)
    return selected


def _prior_fix_items(items: list[Any]) -> list[Any]:
    allowed = ("decision", "verification", "code", "pattern", "incident")
    selected: list[Any] = []
    for item in items:
        typ = _atom_type(item).lower()
        if any(kind in typ for kind in allowed):
            selected.append(item)
    return selected or items[:1]


def _ranked_search_items(
    items: list[Any],
    *,
    finding: Mapping[str, Any],
    files: list[str],
) -> list[Any]:
    scored: list[tuple[float, Any]] = []
    terms = _relevance_terms(finding, files)
    for item in items:
        data = _as_mapping(item)
        score = _float(data.get("score") or data.get("confidence"), default=0.0)
        atom = _as_mapping(data.get("atom"))
        atom_source = atom or data
        payload = _as_mapping(atom_source.get("payload") or data.get("payload"))
        summary = _text(
            atom_source.get("summary")
            or atom_source.get("title")
            or atom_source.get("name")
            or data.get("summary")
            or payload.get("summary")
            or payload.get("title")
        )
        if _looks_low_signal(summary):
            continue
        haystack = " ".join(
            _text(value).lower()
            for value in (
                summary,
                atom_source.get("repo"),
                atom_source.get("path"),
                payload.get("repo"),
                payload.get("path"),
                payload.get("file"),
            )
        )
        term_hits = sum(1 for term in terms if term and term in haystack)
        typ = _atom_type(item).lower()
        type_boost = 0.08 if any(kind in typ for kind in ("policy", "decision", "verification", "code", "pattern")) else 0.0
        relevance = score + (0.07 * term_hits) + type_boost
        if score < _MIN_SEARCH_SCORE and term_hits == 0:
            continue
        if term_hits == 0 and "document" in typ and score < 0.57:
            continue
        scored.append((relevance, item))
    scored.sort(key=lambda pair: pair[0], reverse=True)
    return [item for _, item in scored[:8]]


def _normalise_atoms(items: list[Any], *, limit: int) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    for raw in items:
        item = _as_mapping(raw)
        nested_atom = _as_mapping(item.get("atom"))
        atom_source = nested_atom or item
        payload = _as_mapping(atom_source.get("payload") or item.get("payload"))
        atom_id = _text(
            atom_source.get("atom_id")
            or atom_source.get("id")
            or item.get("atom_id")
            or item.get("id")
            or payload.get("atom_id")
        )
        summary = _text(
            atom_source.get("summary")
            or atom_source.get("headline")
            or atom_source.get("title")
            or atom_source.get("name")
            or atom_source.get("reason")
            or atom_source.get("description")
            or item.get("summary")
            or item.get("headline")
            or item.get("title")
            or payload.get("summary")
            or payload.get("title")
            or payload.get("message")
        )
        if not summary and not atom_id:
            continue
        key = atom_id or summary
        if key in seen:
            continue
        seen.add(key)
        atom = {
            "atom_id": atom_id or None,
            "type": _text(
                atom_source.get("type")
                or atom_source.get("atom_type")
                or item.get("type")
                or item.get("atom_type")
                or payload.get("type")
            )
            or None,
            "summary": _truncate(summary or atom_id),
        }
        url = _text(atom_source.get("url") or item.get("url") or payload.get("url"))
        if url:
            atom["url"] = url
        score = item.get("score") or item.get("confidence")
        if score is not None:
            atom["score"] = score
        out.append(atom)
        if len(out) >= limit:
            break
    return out


def _atom_type(item: Any) -> str:
    data = _as_mapping(item)
    atom = _as_mapping(data.get("atom"))
    payload = _as_mapping(data.get("payload") or atom.get("payload"))
    return _text(
        data.get("type")
        or data.get("atom_type")
        or atom.get("type")
        or atom.get("atom_type")
        or payload.get("type")
    )


def _relevance_terms(finding: Mapping[str, Any], files: list[str]) -> set[str]:
    raw = " ".join(
        _text(value)
        for value in (
            finding.get("title"),
            finding.get("name"),
            finding.get("category"),
            finding.get("description"),
            " ".join(files),
        )
    ).lower()
    terms: set[str] = set()
    for token in raw.replace("/", " ").replace("_", " ").replace("-", " ").split():
        cleaned = "".join(ch for ch in token if ch.isalnum())
        if len(cleaned) >= 4 and cleaned not in {"with", "from", "this", "that", "codebase"}:
            terms.add(cleaned)
    for file_path in files:
        parts = file_path.replace("\\", "/").split("/")
        if parts:
            terms.add(parts[-1].split(".")[0].lower())
        if len(parts) >= 3:
            terms.add(parts[-3].lower())
    return terms


def _looks_low_signal(summary: str) -> bool:
    if not summary:
        return True
    compact = summary.strip().lower()
    if len(compact) < 4:
        return True
    uuidish = sum(1 for ch in compact if ch.isdigit() or ch == "-")
    if uuidish >= max(8, len(compact) // 2) and len(compact) < 80:
        return True
    low_signal_titles = {"1:1 notes", "q2 planning - rough thoughts", "q2 planning — rough thoughts"}
    return compact in low_signal_titles


def _actionable_guidance(
    *,
    finding: Mapping[str, Any],
    files: list[str],
    policies: list[Mapping[str, Any]],
    threats: list[Mapping[str, Any]],
    prior_fixes: list[Mapping[str, Any]],
) -> dict[str, Any]:
    title = _text(finding.get("title") or finding.get("name")).lower()
    must: list[str] = []
    should: list[str] = []
    avoid: list[str] = [
        "Do not broaden the patch beyond the cited source path unless the vulnerable call site requires it.",
        "Do not invent framework APIs, dependencies, environment variables, or helper modules not visible in source context.",
        "Do not rewrite unrelated business logic or change public function return shapes.",
    ]
    if files:
        must.append(f"Patch the vulnerable path first: {files[0]}.")
    if "authorization" in title or "unauthorized" in title:
        must.append("Enforce authorization at the data mutation/read boundary using existing user or tenant ownership data.")
        avoid.append("Do not only add input validation; the fix must block cross-user access.")
    if "invoice" in title and "validation" in title:
        must.append("Validate invoice item type, count, amount parsing, positivity, and upper bounds before arithmetic.")
    if "idempotency" in title:
        must.append("Require caller-provided idempotency or check existing payment intent before creating a new one.")
    if "webhook" in title and "payload" in title:
        must.append("Validate parsed webhook structure and allowed event types after signature verification.")
    if "rate limiting" in title or "rate limit" in title:
        must.append("Use an existing rate-limit mechanism if present; otherwise keep any local limiter bounded and thread-safe.")
    if "state machine" in title or "invalid refunds" in title:
        must.append("Make refund state transition conditional on the current successful/paid state.")
    for atom in prior_fixes[:2]:
        summary = _text(atom.get("summary"))
        if summary:
            should.append(f"Consider prior successful pattern: {summary}")
    for atom in policies[:2]:
        summary = _text(atom.get("summary"))
        if summary:
            should.append(f"Respect policy: {summary}")
    for atom in threats[:1]:
        summary = _text(atom.get("summary"))
        if summary:
            should.append(f"Account for threat context: {summary}")
    return {
        "must": _dedupe(must)[:4],
        "should": _dedupe(should)[:4],
        "avoid": _dedupe(avoid)[:4],
    }


def _related_files(
    governance: Mapping[str, Any],
    search_items: list[Any],
    *,
    fallback_files: list[str],
) -> list[str]:
    files: list[str] = []
    for raw in _bucket(governance, "related_files", "files"):
        if isinstance(raw, Mapping):
            _append_text(files, raw.get("file") or raw.get("path") or raw.get("file_path"))
        else:
            _append_text(files, raw)
    for raw in search_items:
        item = _as_mapping(raw)
        payload = _as_mapping(item.get("payload"))
        _append_text(files, item.get("file") or item.get("path") or item.get("file_path"))
        _append_text(files, payload.get("file") or payload.get("path") or payload.get("file_path"))
    return _dedupe([*files, *fallback_files])[:_MAX_FILES]


def _dependencies(governance: Mapping[str, Any], search_items: list[Any]) -> list[str]:
    deps: list[str] = []
    for raw in _bucket(governance, "dependencies", "services"):
        if isinstance(raw, Mapping):
            _append_text(deps, raw.get("name") or raw.get("service") or raw.get("id"))
        else:
            _append_text(deps, raw)
    for raw in search_items:
        payload = _as_mapping(_as_mapping(raw).get("payload"))
        nested = payload.get("dependencies")
        if isinstance(nested, (list, tuple)):
            for dep in nested:
                if isinstance(dep, Mapping):
                    _append_text(deps, dep.get("name") or dep.get("service") or dep.get("id"))
                else:
                    _append_text(deps, dep)
    return _dedupe(deps)[:8]


def _guidance_summary(
    governance: Mapping[str, Any],
    policies: list[Mapping[str, Any]],
    threats: list[Mapping[str, Any]],
) -> str:
    extras = _as_mapping(governance.get("extras"))
    direct = _text(
        governance.get("guidance_summary")
        or governance.get("summary")
        or extras.get("answer_markdown")
        or extras.get("narrative")
    )
    if direct:
        return _truncate(direct)
    summaries = [
        _text(item.get("summary"))
        for item in [*policies[:2], *threats[:2]]
        if _text(item.get("summary"))
    ]
    return _truncate(" ".join(summaries))


def _has_tests(governance: Mapping[str, Any], search_items: list[Any]) -> bool:
    if bool(governance.get("has_tests")):
        return True
    for item in search_items:
        data = _as_mapping(item)
        payload = _as_mapping(data.get("payload"))
        typ = _text(data.get("type") or data.get("atom_type")).lower()
        path = _text(data.get("file") or payload.get("file") or payload.get("path")).lower()
        if bool(payload.get("has_tests")) or "verification" in typ or "test" in path:
            return True
    return False


def _is_hot_path(governance: Mapping[str, Any], search_items: list[Any]) -> bool:
    if bool(governance.get("is_hot_path") or governance.get("hot_path")):
        return True
    for item in search_items:
        payload = _as_mapping(_as_mapping(item).get("payload"))
        if bool(payload.get("is_hot_path") or payload.get("hot_path")):
            return True
    return False


def _cite_atom_ids(items: list[Mapping[str, Any]]) -> list[str]:
    ids = [_text(item.get("atom_id")) for item in items if _text(item.get("atom_id"))]
    return _dedupe(ids)[:_MAX_CITE_IDS]


def _trim_to_budget(context: dict[str, Any]) -> dict[str, Any]:
    prompt = context["prompt_context"]
    evidence = context["evidence"]
    for field in ("prior_fixes", "threats", "policies", "related_files"):
        while _approx_tokens(context) > _MAX_CONTEXT_TOKENS and len(prompt.get(field) or []) > 1:
            prompt[field].pop()
    for field in ("recent_incidents", "dependencies"):
        while _approx_tokens(context) > _MAX_CONTEXT_TOKENS and len(evidence.get(field) or []) > 1:
            evidence[field].pop()
    if _approx_tokens(context) > _MAX_CONTEXT_TOKENS:
        prompt["guidance_summary"] = _truncate(prompt.get("guidance_summary"), limit=300)
    return context


def _approx_tokens(value: Any) -> int:
    try:
        text = json.dumps(value, sort_keys=True, default=str)
    except Exception:
        text = str(value)
    return max(1, len(text) // 4)


def _append_text(values: list[str], value: Any) -> None:
    text = _text(value)
    if text:
        values.append(text)


def _text(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, str):
        return value.strip()
    if isinstance(value, (int, float, bool)):
        return str(value)
    return ""


def _float(value: Any, *, default: float = 0.0) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _truncate(value: Any, *, limit: int = _MAX_TEXT_CHARS) -> str:
    text = _text(value)
    if len(text) <= limit:
        return text
    return text[: limit - 1].rstrip() + "..."


def _dedupe(values: list[str]) -> list[str]:
    seen: set[str] = set()
    out: list[str] = []
    for value in values:
        if value in seen:
            continue
        seen.add(value)
        out.append(value)
    return out


__all__ = [
    "build_autofix_brain_context",
    "_finding_files",
    "_finding_id",
    "_finding_query",
    "_repo_names",
]
