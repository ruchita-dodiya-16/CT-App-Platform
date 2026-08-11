"""ChangeCorrelator — mints / propagates change_id; emits ChangeAtom on intent.

Subscribes to:
  raw.ide      (for `secure_intent` events → mint)
  raw.git      (for branch / trailer / PR marker propagation)
  raw.ado      (same as git)
  raw.runtime  (incident back-link)
  raw.generic  (incident back-link via JSONPath-resolved fields)
"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import UTC, datetime
from typing import Any

from extractors._framework.base import (
    ExtractorContext,
    ExtractorResult,
    WebhookExtractor,
)
from extractors._framework.pii_gate import _coerce_scan_text
from extractors._framework.producer import producer
from extractors.change_correlator.id_minter import (
    CHANGE_ID_HTML_RE,
    CHANGE_ID_TOKEN_RE,
    CHANGE_ID_TRAILER_RE,
    mint_change_id,
)
from extractors.change_correlator.similarity_match import (
    find_recent_change_for_incident,
    find_similar_change,
)


def _now_iso() -> str:
    return datetime.now(UTC).isoformat()


def _extract_change_id_from_text(*texts: Any) -> tuple[str | None, float]:
    """Returns (change_id, confidence) per propagation priority."""
    for fragment in texts:
        text = _coerce_scan_text(fragment)
        if not text:
            continue
        m = CHANGE_ID_TRAILER_RE.search(text)
        if m:
            return m.group(1), 1.0
        m = CHANGE_ID_HTML_RE.search(text)
        if m:
            return m.group(1), 1.0
        m = CHANGE_ID_TOKEN_RE.search(text)
        if m:
            return m.group(1), 0.95
    return None, 0.0


def _pr_payload(raw: Mapping[str, Any]) -> dict[str, Any]:
    """Extract stable PR metadata for later cross-source link repair."""
    pr = raw.get("pull_request") if isinstance(raw.get("pull_request"), dict) else {}
    repository = raw.get("repository") if isinstance(raw.get("repository"), dict) else {}
    repo = raw.get("repo") or repository.get("full_name", "")
    payload: dict[str, Any] = {}
    if repo:
        payload["repo"] = repo
    if pr.get("number") is not None:
        payload["pr_number"] = pr.get("number")
    if pr.get("html_url"):
        payload["pr_url"] = pr.get("html_url")
    head = pr.get("head") if isinstance(pr.get("head"), dict) else {}
    base = pr.get("base") if isinstance(pr.get("base"), dict) else {}
    if head.get("ref"):
        payload["head_ref"] = head.get("ref")
    if head.get("sha"):
        payload["head_sha"] = head.get("sha")
    if base.get("ref"):
        payload["base_ref"] = base.get("ref")
    if raw.get("files"):
        paths = [
            p.get("path") if isinstance(p, dict) else p
            for p in (raw.get("files") or [])
        ]
        payload["affected_paths"] = [p for p in paths if isinstance(p, str)]
    return payload


class ChangeCorrelator(WebhookExtractor):
    name = "change_correlator"
    consume_topics = ("raw.ide", "raw.git", "raw.ado", "raw.runtime", "raw.generic")
    pii_allowlist = ("path", "ref", "branch", "title")

    async def parse(
        self, raw: Mapping[str, Any], ctx: ExtractorContext
    ) -> ExtractorResult:
        kind = raw.get("kind") or raw.get("event_kind") or raw.get("event_type")
        result = ExtractorResult()

        # 1. secure_intent in IDE → mint a new ChangeAtom + IntentAtom.
        # If ``change_id`` is already set (demo seed, replays), always materialise
        # it. Otherwise only mint from IDE-ish sources so random prompts don't
        # spawn Changes.
        _src = raw.get("source")
        _ideish = _src in ("ide", "ide_cursor", None, "", "cursor", "vscode")
        if kind == "secure_intent" and (raw.get("change_id") or _ideish):
            change_id = raw.get("change_id") or mint_change_id()
            actor = raw.get("actor") or raw.get("user", "unknown")
            summary = raw.get("summary") or raw.get("intent") or "(no summary)"
            change_atom = self._build_change_atom(
                org_id=ctx.org_id,
                change_id=change_id,
                origin="secure_intent",
                title=summary,
                actor=actor,
                affected_services=list(raw.get("affected_services") or []),
                event_time=raw.get("event_time") or _now_iso(),
            )
            result.atoms.append(change_atom)
            result.atoms.append(
                {
                    "id": f"int_{change_id[4:]}",
                    "org_id": ctx.org_id,
                    "type": "intent",
                    "schema_version": "atom.v1",
                    "source_system": "change_correlator:secure_intent",
                    "detection_method": "human",
                    "confidence": 1.0,
                    "change_id": change_id,
                    "change_id_confidence": 1.0,
                    "event_time": raw.get("event_time") or _now_iso(),
                    "evidence": (raw.get("raw_prompt") or summary)[:512],
                    "payload": {
                        "summary": summary,
                        "actor": actor,
                        "surface": "secure_intent",
                        "affected_repos": list(raw.get("affected_repos") or []),
                        "affected_services": list(raw.get("affected_services") or []),
                        "raw_prompt": (raw.get("raw_prompt") or "")[:2048],
                    },
                }
            )
            # Stamp back to the bus so other extractors see the resolved change_id.
            await producer.emit(
                topic="atoms.change",
                key=ctx.org_id,
                payload={"id": change_id, "org_id": ctx.org_id, "kind": "minted"},
            )
            result.extras["change_id"] = change_id
            return result

        # 2-4. Try to extract change_id from incoming payload's metadata.
        cid, conf = _extract_change_id_from_text(
            raw.get("ref"),
            raw.get("branch"),
            raw.get("body"),
            raw.get("commit_message"),
            raw.get("description"),
            raw.get("pr_body"),
            raw.get("pull_request", {}).get("body")
            if isinstance(raw.get("pull_request"), dict)
            else None,
            raw.get("pull_request", {}).get("head", {}).get("ref")
            if isinstance(raw.get("pull_request"), dict)
            else None,
        )

        # 5. Similarity fallback for git/ado events that touch files.
        if not cid and self._writer is not None and raw.get("files"):
            paths = [
                p
                for p in (
                    _coerce_scan_text(x) for x in (raw.get("files") or [])
                )
                if p
            ]
            similar = await find_similar_change(
                writer=self._writer,
                org_id=ctx.org_id,
                paths=paths,
                actor=raw.get("actor") or raw.get("user"),
            )
            if similar:
                cid, conf = similar

        # 6. Incident back-link for runtime/incident events.
        if (
            not cid
            and self._writer is not None
            and (
                kind
                in ("incident", "runtime_alert", "pagerduty_incident", "sentry_event")
            )
        ):
            aff_paths = [
                p
                for p in (
                    _coerce_scan_text(x) for x in (raw.get("affected_paths") or [])
                )
                if p
            ]
            similar = await find_recent_change_for_incident(
                writer=self._writer,
                org_id=ctx.org_id,
                affected_paths=aff_paths,
                affected_services=list(raw.get("affected_services") or []),
            )
            if similar:
                cid, conf = similar

        # 7. Below threshold → mint a fresh Change so no event is orphaned.
        if not cid:
            cid = mint_change_id()
            conf = 0.5
            pr = raw.get("pull_request") if isinstance(raw.get("pull_request"), dict) else {}
            title_guess = (
                raw.get("title")
                or pr.get("title")
                or raw.get("summary")
                or "(orphan-resolved)"
            )
            result.atoms.append(
                self._build_change_atom(
                    org_id=ctx.org_id,
                    change_id=cid,
                    origin="auto_minted",
                    title=str(title_guess)[:512],
                    actor=raw.get("actor") or raw.get("user") or "system",
                    affected_services=list(raw.get("affected_services") or []),
                    event_time=raw.get("event_time") or _now_iso(),
                    extra_payload=_pr_payload(raw),
                )
            )
        else:
            # Propagated id (PR marker, trailer, branch token, similarity, incident).
            # Emit / refresh the Change spine so brain-api ``GET /v1/changes`` and
            # change_edge_linker can MATCH (c:ChangeAtom {{id: change_id}}).
            pr = raw.get("pull_request") if isinstance(raw.get("pull_request"), dict) else {}
            title_guess = (
                raw.get("title")
                or pr.get("title")
                or raw.get("summary")
                or "(git propagation)"
            )
            result.atoms.append(
                self._build_change_atom(
                    org_id=ctx.org_id,
                    change_id=cid,
                    origin="propagated",
                    title=str(title_guess)[:512],
                    actor=raw.get("actor") or raw.get("user") or "system",
                    affected_services=list(raw.get("affected_services") or []),
                    event_time=raw.get("event_time") or _now_iso(),
                    extra_payload=_pr_payload(raw),
                )
            )

        # Stamp back to the bus so the source-specific extractor (github_extractor,
        # etc.) sees the resolved change_id when it consumes the same raw event
        # downstream. (The source extractors run independently and re-resolve.)
        result.extras["change_id"] = cid
        result.extras["change_id_confidence"] = conf
        return result

    def _build_change_atom(
        self,
        *,
        org_id: int,
        change_id: str,
        origin: str,
        title: str,
        actor: str,
        affected_services: list[str],
        event_time: str,
        extra_payload: Mapping[str, Any] | None = None,
    ) -> dict[str, Any]:
        payload = {
            "title": title,
            "status": "intent",
            "origin": origin,
            "primary_owner": actor,
            "affected_services": affected_services,
            "last_event_at": event_time,
            "decision_count": 0,
            "risk_count": 0,
            "risk_count_critical": 0,
            "feedback_count": 0,
            "agent_action_count": 0,
            "verification_count": 0,
            "readiness_score": 0.0,
            "readiness_band": "warn",
            "readiness_components": {
                "plan_check_pass_rate": 0.0,
                "risk_score": 1.0,
                "human_review_coverage": 0.0,
                "precedent_safety": 1.0,
                "sample_sizes": {},
            },
            "readiness_computed_at": event_time,
        }
        if extra_payload:
            payload.update({k: v for k, v in extra_payload.items() if v not in (None, "", [])})
        return {
            "id": change_id,
            "org_id": org_id,
            "type": "change",
            "schema_version": "atom.v1",
            "source_system": "change_correlator",
            "detection_method": "deterministic",
            "confidence": 1.0,
            "change_id": change_id,
            "change_id_confidence": 1.0,
            "event_time": event_time,
            "evidence": (title or "")[:512],
            "payload": payload,
        }
