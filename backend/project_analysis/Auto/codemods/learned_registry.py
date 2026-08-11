"""AutoFix Codemode Learning Registry.

Stores, searches, and manages ``LearnedCodemode`` patterns extracted from
successful Tier-1 auto-merged and Tier-2 approved fixes.  These patterns allow
future identical or similar threats to be fixed deterministically — without
invoking the LLM patch agent — when a high-confidence match is found.

Architecture overview:
  - ``LearnedCodemode``     — immutable pattern dataclass with full audit metadata.
  - ``CodemodeRegistry``    — in-process registry with search/register/promote/quarantine.
  - ``InMemoryCodemodeStore`` — test-only volatile store.
  - ``JSONFileCodemodeStore``  — production file-backed store (analysis root).
  - Confidence dynamics: each successful reuse increments confidence; a revert
    or failed simulation decrements it.  Confidence below the quarantine floor
    causes automatic quarantine.

Extraction from fixes:
  - After Tier-1 auto-merge (and stabilization window): extract AST pattern,
    register with ``origin="tier1_automerge"``.
  - After Tier-2 merge approval + CI pass: extract pattern immediately,
    register with ``origin="tier2_approved"``.
  - After revert: quarantine any associated codemode.
"""

from __future__ import annotations

import json
import logging
import re
import uuid
from dataclasses import dataclass, field, asdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Protocol

logger = logging.getLogger(__name__)

# Confidence thresholds.
_DEFAULT_CONFIDENCE = 0.70
_CONFIDENCE_INCREMENT = 0.05   # per successful reuse
_CONFIDENCE_DECREMENT = 0.15   # per failure/revert
_QUARANTINE_FLOOR = 0.20       # auto-quarantine below this
_MAX_CONFIDENCE = 0.99


# ── Dataclass models ──────────────────────────────────────────────────────────


@dataclass
class LearnedCodemode:
    """A pattern learned from a successful AutoFix.

    Immutable after registration — create a new version when the pattern is
    updated (e.g. after promotion or quarantine).
    """

    id: str = field(default_factory=lambda: str(uuid.uuid4())[:12])

    # Classification keys (used by search).
    cwe: str = ""              # e.g. "CWE-89"
    threat_type: str = ""      # e.g. "sql_injection"
    exploit_type: str = ""     # e.g. "classic_sqli"
    language: str = ""         # e.g. "python"
    framework: str = ""        # e.g. "django", "flask"

    # Pattern descriptors.
    vulnerable_api: str = ""         # e.g. "cursor.execute"
    sink_pattern: str = ""           # regex matching the sink call
    source_pattern: str = ""         # regex matching the taint source
    patch_structure: str = ""        # human-readable description of the fix pattern
    patch_template: str = ""         # unified diff template or structured fix

    # Confidence and status.
    confidence: float = _DEFAULT_CONFIDENCE
    status: str = "active"  # "active" | "quarantined" | "deprecated"
    quarantine_reason: str = ""

    # Provenance.
    origin: str = "tier1_automerge"  # "tier1_automerge" | "tier2_approved" | "manual"
    originating_finding_id: str = ""
    originating_run_id: str = ""
    originating_pr_number: int | None = None
    originating_merge_sha: str = ""
    originating_commit: str = ""

    # Reuse statistics.
    reuse_count: int = 0
    success_count: int = 0
    failure_count: int = 0
    revert_count: int = 0

    # Validation / simulation history (last N results, abbreviated).
    simulation_history: list[dict[str, Any]] = field(default_factory=list)
    validation_history: list[dict[str, Any]] = field(default_factory=list)

    # Timestamps.
    created_at: str = field(
        default_factory=lambda: datetime.now(timezone.utc).isoformat()
    )
    last_used_at: str = ""
    promoted_at: str = ""

    def is_usable(self) -> bool:
        return self.status == "active" and self.confidence >= _QUARANTINE_FLOOR

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        return d


@dataclass
class RankedCodemode:
    """A search result from ``CodemodeRegistry.search``."""

    codemode: LearnedCodemode
    score: float  # 0.0 – 1.0 relevance score
    match_reasons: list[str] = field(default_factory=list)


# ── Store protocol ────────────────────────────────────────────────────────────


class CodemodeStore(Protocol):
    """Persistence interface for ``CodemodeRegistry``."""

    def load_all(self) -> list[LearnedCodemode]:
        ...

    def save(self, codemode: LearnedCodemode) -> None:
        ...

    def delete(self, codemode_id: str) -> None:
        ...


# ── Registry ─────────────────────────────────────────────────────────────────


class CodemodeRegistry:
    """In-process registry of learned codemodes.

    Thread-safety: Not thread-safe.  For production use, wrap in a process-level
    singleton initialized at startup and never write concurrently.
    """

    def __init__(self, store: CodemodeStore | None = None) -> None:
        self._store = store
        self._codemodes: dict[str, LearnedCodemode] = {}
        if store is not None:
            for cm in store.load_all():
                self._codemodes[cm.id] = cm

    # ── CRUD ──────────────────────────────────────────────────────────

    def register(self, codemode: LearnedCodemode) -> LearnedCodemode:
        """Add a new codemode to the registry.

        Returns the registered codemode (may have its ``id`` assigned).
        """
        if not codemode.id:
            codemode = LearnedCodemode(**{**asdict(codemode), "id": str(uuid.uuid4())[:12]})
        self._codemodes[codemode.id] = codemode
        self._persist(codemode)
        logger.info(
            "CodemodeRegistry: registered codemode %s (threat=%s lang=%s origin=%s)",
            codemode.id,
            codemode.threat_type,
            codemode.language,
            codemode.origin,
        )
        return codemode

    def get_by_id(self, codemode_id: str) -> LearnedCodemode | None:
        return self._codemodes.get(codemode_id)

    def all_active(self) -> list[LearnedCodemode]:
        return [c for c in self._codemodes.values() if c.is_usable()]

    # ── Search ────────────────────────────────────────────────────────

    def search(
        self,
        *,
        threat_type: str = "",
        language: str = "",
        framework: str = "",
        cwe: str = "",
        vulnerable_api: str = "",
        exploit_type: str = "",
        top_k: int = 5,
    ) -> list[RankedCodemode]:
        """Search for matching codemodes ordered by relevance score.

        Scoring (additive):
          +0.40  threat_type exact match
          +0.25  language exact match
          +0.15  cwe exact match
          +0.10  framework exact match
          +0.10  exploit_type exact match
          +0.05  vulnerable_api substring match
          × confidence  (multiplicative weight)
        """
        results: list[RankedCodemode] = []
        for cm in self._codemodes.values():
            if not cm.is_usable():
                continue
            score = 0.0
            reasons: list[str] = []

            if threat_type and cm.threat_type.lower() == threat_type.lower():
                score += 0.40
                reasons.append("threat_type_match")
            if language and cm.language.lower() == language.lower():
                score += 0.25
                reasons.append("language_match")
            if cwe and cm.cwe.upper() == cwe.upper():
                score += 0.15
                reasons.append("cwe_match")
            if framework and cm.framework.lower() == framework.lower():
                score += 0.10
                reasons.append("framework_match")
            if exploit_type and cm.exploit_type.lower() == exploit_type.lower():
                score += 0.10
                reasons.append("exploit_type_match")
            if vulnerable_api and cm.vulnerable_api and vulnerable_api.lower() in cm.vulnerable_api.lower():
                score += 0.05
                reasons.append("vulnerable_api_match")

            if score == 0.0:
                continue

            # Weight by confidence.
            weighted = score * cm.confidence
            results.append(RankedCodemode(codemode=cm, score=weighted, match_reasons=reasons))

        results.sort(key=lambda r: r.score, reverse=True)
        return results[:top_k]

    # ── Confidence dynamics ───────────────────────────────────────────

    def promote(self, codemode_id: str, *, reason: str = "successful_reuse") -> LearnedCodemode | None:
        """Increment confidence after a successful reuse.  Auto-caps at MAX_CONFIDENCE."""
        cm = self._codemodes.get(codemode_id)
        if cm is None:
            return None
        new_confidence = min(_MAX_CONFIDENCE, cm.confidence + _CONFIDENCE_INCREMENT)
        updated = LearnedCodemode(
            **{
                **asdict(cm),
                "confidence": new_confidence,
                "reuse_count": cm.reuse_count + 1,
                "success_count": cm.success_count + 1,
                "last_used_at": datetime.now(timezone.utc).isoformat(),
                "promoted_at": datetime.now(timezone.utc).isoformat(),
            }
        )
        self._codemodes[codemode_id] = updated
        self._persist(updated)
        logger.info(
            "CodemodeRegistry: promoted %s confidence %.2f→%.2f (%s)",
            codemode_id,
            cm.confidence,
            new_confidence,
            reason,
        )
        return updated

    def quarantine(self, codemode_id: str, *, reason: str) -> LearnedCodemode | None:
        """Disable a codemode due to revert/failure.  Persists status=quarantined."""
        cm = self._codemodes.get(codemode_id)
        if cm is None:
            return None
        new_confidence = max(0.0, cm.confidence - _CONFIDENCE_DECREMENT)
        new_status = "quarantined" if new_confidence < _QUARANTINE_FLOOR else cm.status
        updated = LearnedCodemode(
            **{
                **asdict(cm),
                "confidence": new_confidence,
                "status": new_status,
                "quarantine_reason": reason,
                "failure_count": cm.failure_count + 1,
                "reuse_count": cm.reuse_count + 1,
            }
        )
        self._codemodes[codemode_id] = updated
        self._persist(updated)
        logger.warning(
            "CodemodeRegistry: quarantined %s confidence %.2f→%.2f reason=%s",
            codemode_id,
            cm.confidence,
            new_confidence,
            reason,
        )
        return updated

    def record_revert(self, codemode_id: str) -> LearnedCodemode | None:
        """Record a revert — quarantines if confidence drops below floor."""
        cm = self._codemodes.get(codemode_id)
        if cm is None:
            return None
        new_confidence = max(0.0, cm.confidence - _CONFIDENCE_DECREMENT * 2)
        updated = LearnedCodemode(
            **{
                **asdict(cm),
                "confidence": new_confidence,
                "status": "quarantined" if new_confidence < _QUARANTINE_FLOOR else cm.status,
                "quarantine_reason": "reverted" if new_confidence < _QUARANTINE_FLOOR else cm.quarantine_reason,
                "revert_count": cm.revert_count + 1,
                "failure_count": cm.failure_count + 1,
            }
        )
        self._codemodes[codemode_id] = updated
        self._persist(updated)
        logger.warning(
            "CodemodeRegistry: revert recorded for %s — confidence %.2f→%.2f status=%s",
            codemode_id,
            cm.confidence,
            new_confidence,
            updated.status,
        )
        return updated

    # ── Internal ──────────────────────────────────────────────────────

    def _persist(self, codemode: LearnedCodemode) -> None:
        if self._store is not None:
            try:
                self._store.save(codemode)
            except Exception as exc:
                logger.warning("CodemodeRegistry: persist failed for %s: %s", codemode.id, exc)


# ── Pattern extraction helpers ────────────────────────────────────────────────


def extract_codemode_from_result(
    *,
    finding: dict[str, Any],
    patch_diff: str,
    language: str,
    framework: str = "",
    origin: str = "tier1_automerge",
    pr_number: int | None = None,
    merge_sha: str = "",
    run_id: str = "",
    confidence: float = _DEFAULT_CONFIDENCE,
) -> LearnedCodemode | None:
    """Extract a ``LearnedCodemode`` from a successful AutoFix result.

    Returns ``None`` if the patch_diff is empty or the finding lacks enough
    metadata to create a useful pattern.
    """
    if not patch_diff.strip():
        return None

    finding_id = str(finding.get("finding_id") or finding.get("id") or "")
    threat_type = str(finding.get("threat_type") or finding.get("archetype") or "")
    exploit_type = str(finding.get("exploit_type") or "")
    cwe = str(finding.get("cwe") or "")
    vulnerable_api = str(finding.get("vulnerable_api") or finding.get("control_point") or "")

    if not threat_type and not cwe:
        logger.debug("extract_codemode_from_result: skipping — no threat_type or cwe for %s", finding_id)
        return None

    # Extract a simple patch_structure description from the diff header.
    patch_structure = _summarize_diff_structure(patch_diff)

    return LearnedCodemode(
        cwe=cwe,
        threat_type=threat_type,
        exploit_type=exploit_type,
        language=language,
        framework=framework,
        vulnerable_api=vulnerable_api,
        patch_structure=patch_structure,
        patch_template=patch_diff[:2000],  # Truncate for storage safety.
        confidence=min(_MAX_CONFIDENCE, confidence),
        status="active",
        origin=origin,
        originating_finding_id=finding_id,
        originating_run_id=run_id,
        originating_pr_number=pr_number,
        originating_merge_sha=merge_sha,
    )


# ── Store implementations ─────────────────────────────────────────────────────


class InMemoryCodemodeStore:
    """Volatile in-memory store — for tests and ephemeral runs.

    All data is lost when the process exits.
    """

    def __init__(self) -> None:
        self._data: dict[str, dict[str, Any]] = {}

    def load_all(self) -> list[LearnedCodemode]:
        result: list[LearnedCodemode] = []
        for raw in self._data.values():
            try:
                result.append(LearnedCodemode(**raw))
            except Exception as exc:
                logger.warning("InMemoryCodemodeStore.load_all: skipping corrupt entry: %s", exc)
        return result

    def save(self, codemode: LearnedCodemode) -> None:
        self._data[codemode.id] = codemode.to_dict()

    def delete(self, codemode_id: str) -> None:
        self._data.pop(codemode_id, None)


class JSONFileCodemodeStore:
    """Production JSON-file-backed store.

    Data is persisted to a single JSON file on disk.  Suitable for single-
    process deployments.  For multi-process use, migrate to a DB-backed store.

    File format: ``{ "version": 1, "codemodes": [ {...}, ... ] }``
    """

    def __init__(self, file_path: str | Path) -> None:
        self._path = Path(file_path)

    def load_all(self) -> list[LearnedCodemode]:
        if not self._path.exists():
            return []
        try:
            raw = json.loads(self._path.read_text(encoding="utf-8"))
            entries = raw.get("codemodes", []) if isinstance(raw, dict) else raw
            result: list[LearnedCodemode] = []
            for entry in entries:
                try:
                    result.append(LearnedCodemode(**{k: v for k, v in entry.items() if k in LearnedCodemode.__dataclass_fields__}))
                except Exception as exc:
                    logger.warning("JSONFileCodemodeStore: skipping corrupt entry: %s", exc)
            return result
        except Exception as exc:
            logger.warning("JSONFileCodemodeStore.load_all failed: %s", exc)
            return []

    def save(self, codemode: LearnedCodemode) -> None:
        try:
            all_cm = {cm.id: cm for cm in self.load_all()}
            all_cm[codemode.id] = codemode
            payload = {
                "version": 1,
                "codemodes": [cm.to_dict() for cm in all_cm.values()],
            }
            tmp = self._path.with_suffix(".tmp")
            self._path.parent.mkdir(parents=True, exist_ok=True)
            tmp.write_text(json.dumps(payload, indent=2, default=str), encoding="utf-8")
            tmp.replace(self._path)
        except Exception as exc:
            logger.warning("JSONFileCodemodeStore.save failed: %s", exc)

    def delete(self, codemode_id: str) -> None:
        try:
            all_cm = {cm.id: cm for cm in self.load_all() if cm.id != codemode_id}
            payload = {
                "version": 1,
                "codemodes": [cm.to_dict() for cm in all_cm.values()],
            }
            self._path.write_text(json.dumps(payload, indent=2, default=str), encoding="utf-8")
        except Exception as exc:
            logger.warning("JSONFileCodemodeStore.delete failed: %s", exc)


# ── Global registry singleton (lazy-initialized) ──────────────────────────────

_GLOBAL_REGISTRY: CodemodeRegistry | None = None


def get_global_registry(analysis_root: str | Path | None = None) -> CodemodeRegistry:
    """Return the process-level CodemodeRegistry, creating it if needed.

    Uses a ``JSONFileCodemodeStore`` backed by ``analysis_root`` when provided,
    otherwise falls back to an in-memory store.
    """
    global _GLOBAL_REGISTRY
    if _GLOBAL_REGISTRY is None:
        if analysis_root is not None:
            store: CodemodeStore = JSONFileCodemodeStore(
                Path(analysis_root) / "learned_codemodes.json"
            )
        else:
            store = InMemoryCodemodeStore()
        _GLOBAL_REGISTRY = CodemodeRegistry(store=store)
    return _GLOBAL_REGISTRY


def _summarize_diff_structure(diff: str) -> str:
    """Extract a brief structural description from a unified diff."""
    additions = [l[1:] for l in diff.splitlines() if l.startswith("+") and not l.startswith("+++")]
    removals = [l[1:] for l in diff.splitlines() if l.startswith("-") and not l.startswith("---")]
    files = re.findall(r"^\+\+\+ b/(.+)$", diff, re.MULTILINE)
    return (
        f"files={','.join(files[:3])} "
        f"added={len(additions)} removed={len(removals)}"
    )
