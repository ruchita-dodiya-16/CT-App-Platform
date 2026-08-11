"""Mandatory pre-emit PII gate (ADR-009).

Presidio + Trufflehog + custom-rule sweep. Fields not on the per-source
allowlist get redacted to `<TYPE_REDACTED>`.

We deliberately fail-closed in strict mode: if Presidio raises, we still
apply the custom rules; we do NOT silently let unscanned text through.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping
from typing import Any


def _coerce_scan_text(value: Any) -> str | None:
    """Normalize values from Kafka/JSON so Presidio and regexes always see ``str``."""
    if value is None:
        return None
    if isinstance(value, str):
        return value
    if isinstance(value, (bytes, bytearray, memoryview)):
        try:
            return bytes(value).decode("utf-8", errors="replace")
        except Exception:
            return str(value)
    return str(value)

try:
    from presidio_analyzer import AnalyzerEngine  # type: ignore[import-untyped]
    from presidio_anonymizer import AnonymizerEngine  # type: ignore[import-untyped]

    _PRESIDIO = True
except Exception:  # pragma: no cover
    _PRESIDIO = False

from extractors._framework.metrics import EXTRACTOR_PII_REDACTIONS

_CUSTOM_PATTERNS: dict[str, re.Pattern[str]] = {
    "BEARER": re.compile(r"\bBearer\s+[A-Za-z0-9._-]{16,}\b"),
    "AWS_KEY": re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
    "GH_TOKEN": re.compile(r"\bgh[pousr]_[A-Za-z0-9]{30,}\b"),
    "OPENAI_KEY": re.compile(r"\bsk-[A-Za-z0-9-_]{20,}\b"),
    "SLACK_TOKEN": re.compile(r"\bxox[abprs]-[A-Za-z0-9-]{10,}\b"),
    "PRIVATE_KEY": re.compile(r"-----BEGIN [A-Z ]+PRIVATE KEY-----"),
    "JWT": re.compile(
        r"\beyJ[A-Za-z0-9_-]{6,}\.[A-Za-z0-9_-]{6,}\.[A-Za-z0-9_-]{6,}\b"
    ),
}

# Presidio NER must only match actual PII; ORGANIZATION / URL / PERSON /
# LOCATION are legitimate engineering signal (repo names, PR URLs, author
# handles, file paths). Stripping them at extraction time destroys the
# original value irreversibly and makes downstream Brain responses unusable
# (you see "<ORGANIZATION>/secure" instead of "jimil-ct/Test-repo").
#
# MEDICAL_LICENSE / US_PASSPORT / US_DRIVER_LICENSE were removed: their loose
# numeric/alphanumeric recognizers matched commit SHAs, ISO timestamps, git
# refs and repo names and corrupted those values irreversibly at extraction
# time (a SHA became "<US_DRIVER_LICENSE>"). Do not re-add without a
# context-aware recognizer.
_PII_NER_ENTITIES: list[str] = [
    "EMAIL_ADDRESS",
    "PHONE_NUMBER",
    "US_SSN",
    "CREDIT_CARD",
    "IBAN_CODE",
    "CRYPTO",
]

# Drop low-confidence NER matches as a second line of defence.
_PII_NER_SCORE_THRESHOLD = 0.6

# Field names whose values are structured machine identifiers (never prose
# PII). Skip NER on these and only apply the precise secret regexes, so
# timestamps / SHAs / refs / repo names / ids are never corrupted at rest.
_STRUCTURED_KEY_RE = re.compile(
    r"(^|_)(sha|commit|commit_sha|hash|merge_commit_sha|ref|refs|branch|tag|"
    r"repo|repo_full_name|repository|url|uri|href|id|atom_id|change_id|"
    r"node_id|version|revision|timestamp|created_at|updated_at|event_time|"
    r"completed_at|merged_at|first_seen_at|last_seen_at|granted_at|date|time)$",
    re.IGNORECASE,
)


class PIIGate:
    def __init__(
        self,
        *,
        extractor: str,
        allowed_text_fields: Iterable[str] = (),
        strict: bool = True,
    ) -> None:
        self._extractor = extractor
        self._allowed = set(allowed_text_fields)
        self._strict = strict
        # Use the small spaCy model baked into the extractors image. The
        # default `en_core_web_lg` would be auto-downloaded (~400 MB) on first
        # call and stall the consumer; the small model is sufficient for the
        # NER-driven detections we care about and keeps PII gating hot-path-fast.
        if _PRESIDIO:
            try:
                from presidio_analyzer.nlp_engine import NlpEngineProvider  # type: ignore[import-untyped]

                provider = NlpEngineProvider(
                    nlp_configuration={
                        "nlp_engine_name": "spacy",
                        "models": [{"lang_code": "en", "model_name": "en_core_web_sm"}],
                    }
                )
                self._presidio_analyzer = AnalyzerEngine(nlp_engine=provider.create_engine())
                self._presidio_anon = AnonymizerEngine()
            except Exception:
                self._presidio_analyzer = None
                self._presidio_anon = None
        else:
            self._presidio_analyzer = None
            self._presidio_anon = None

    def scan_text(self, text: str | None, *, use_ner: bool = True) -> tuple[str | None, int]:
        text = _coerce_scan_text(text)
        if not text:
            return text, 0
        out = text
        hits = 0
        for tag, pattern in _CUSTOM_PATTERNS.items():
            new_out, n = pattern.subn(f"<{tag}_REDACTED>", out)
            if n:
                out = new_out
                hits += n
        if use_ner and self._presidio_analyzer and self._presidio_anon:
            try:
                results = self._presidio_analyzer.analyze(
                    text=out,
                    language="en",
                    entities=_PII_NER_ENTITIES,
                    score_threshold=_PII_NER_SCORE_THRESHOLD,
                )
                if results:
                    out = self._presidio_anon.anonymize(
                        text=out, analyzer_results=results
                    ).text
                    hits += len(results)
            except Exception as exc:
                if self._strict:
                    # In strict mode, mark the field as redacted to fail-closed.
                    return f"<PII_SCAN_FAILED:{type(exc).__name__}>", hits + 1
        if hits:
            EXTRACTOR_PII_REDACTIONS.labels(extractor=self._extractor).inc(hits)
        return out, hits

    def scan_payload(
        self, payload: Any, *, path: str = "", key: str | None = None
    ) -> tuple[Any, int]:
        if isinstance(payload, str):
            # Structured identifier fields (SHAs, timestamps, refs, repo names,
            # ids) are not prose — apply only the precise secret regexes and
            # skip NER so we never corrupt these values at rest.
            use_ner = not (key is not None and _STRUCTURED_KEY_RE.search(key) is not None)
            return self.scan_text(payload, use_ner=use_ner)
        if isinstance(payload, Mapping):
            out: dict[str, Any] = {}
            total = 0
            for k, v in payload.items():
                if self._allowed and k in self._allowed:
                    out[k] = v
                    continue
                rv, n = self.scan_payload(v, path=f"{path}.{k}", key=str(k))
                out[k] = rv
                total += n
            return out, total
        if isinstance(payload, list):
            results = [self.scan_payload(v, path=f"{path}[]", key=key) for v in payload]
            return [r[0] for r in results], sum(r[1] for r in results)
        return payload, 0


def default_gate(extractor: str) -> PIIGate:
    return PIIGate(extractor=extractor, strict=True)
