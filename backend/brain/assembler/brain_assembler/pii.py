"""Lightweight query-time PII redactor for assembler hot paths."""

from __future__ import annotations

import re
from collections.abc import Mapping
from typing import Any

try:
    from presidio_analyzer import AnalyzerEngine  # type: ignore[import-untyped]
    from presidio_anonymizer import AnonymizerEngine  # type: ignore[import-untyped]

    _PRESIDIO_AVAILABLE = True
except Exception:  # pragma: no cover - environment-dependent
    _PRESIDIO_AVAILABLE = False
    AnalyzerEngine = None  # type: ignore[assignment]
    AnonymizerEngine = None  # type: ignore[assignment]


_CUSTOM_RULES: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("BEARER", re.compile(r"\bBearer\s+[A-Za-z0-9._-]{16,}\b")),
    ("AWS_KEY", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
    ("GH_TOKEN", re.compile(r"\bgh[pousr]_[A-Za-z0-9]{30,}\b")),
    ("OPENAI_KEY", re.compile(r"\bsk-[A-Za-z0-9-_]{20,}\b")),
    ("PRIVATE_KEY", re.compile(r"-----BEGIN [A-Z ]+PRIVATE KEY-----")),
    ("EMAIL", re.compile(r"\b[\w.+-]+@[\w-]+\.[\w.-]+\b")),
    ("IPV4", re.compile(r"\b(?:\d{1,3}\.){3}\d{1,3}\b")),
)

# Only run high-precision Presidio recognizers. The default recognizer set
# (US_DRIVER_LICENSE, MEDICAL_LICENSE, US_ITIN, US_PASSPORT, US_BANK_NUMBER,
# DATE_TIME, URL, IP_ADDRESS, PERSON, LOCATION, ...) has loose patterns that
# matched commit SHAs, timestamps, git refs and repo names and corrupted them
# at rest (e.g. a SHA became "<US_DRIVER_LICENSE>"). Restrict to entities that
# are genuinely PII and have low false-positive rates on engineering data.
_PRESIDIO_ENTITIES: tuple[str, ...] = (
    "EMAIL_ADDRESS",
    "PHONE_NUMBER",
    "CREDIT_CARD",
    "US_SSN",
    "IBAN_CODE",
    "CRYPTO",
)

# Drop low-confidence matches; the noisy recognizers we exclude above tend to
# fire with low scores, this is a second line of defence.
_PRESIDIO_SCORE_THRESHOLD = 0.6

# Field names whose values are structured machine identifiers (never prose
# PII). We skip NLP/NER on these entirely and only apply the precise secret
# regexes, so timestamps / SHAs / refs / repo names / ids survive intact.
_STRUCTURED_KEY_RE = re.compile(
    r"(^|_)(sha|commit|commit_sha|hash|merge_commit_sha|ref|refs|branch|tag|"
    r"repo|repo_full_name|repository|url|uri|href|id|atom_id|change_id|"
    r"node_id|version|revision|timestamp|created_at|updated_at|event_time|"
    r"completed_at|merged_at|first_seen_at|last_seen_at|granted_at|date|time)$",
    re.IGNORECASE,
)


class PIIRedactor:
    """Best-effort redactor that never fails a request path."""

    def __init__(self, *, use_presidio: bool = True) -> None:
        self._presidio_enabled = use_presidio and _PRESIDIO_AVAILABLE
        if self._presidio_enabled:
            try:
                from presidio_analyzer.nlp_engine import NlpEngineProvider  # type: ignore[import-untyped]

                provider = NlpEngineProvider(
                    nlp_configuration={
                        "nlp_engine_name": "spacy",
                        "models": [{"lang_code": "en", "model_name": "en_core_web_sm"}],
                    }
                )
                self._analyzer = AnalyzerEngine(nlp_engine=provider.create_engine())
            except Exception:
                self._presidio_enabled = False
                self._analyzer = None
        else:
            self._analyzer = None
        self._anonymizer = AnonymizerEngine() if self._presidio_enabled else None

    def redact_text(self, text: str, *, use_ner: bool = True) -> tuple[str, int]:
        if not text:
            return text, 0
        hits = 0
        out = text
        for tag, pattern in _CUSTOM_RULES:
            new_out, n = pattern.subn(f"<{tag}_REDACTED>", out)
            if n:
                out = new_out
                hits += n
        if use_ner and self._presidio_enabled and self._analyzer and self._anonymizer:
            try:
                results = self._analyzer.analyze(
                    text=out,
                    language="en",
                    entities=list(_PRESIDIO_ENTITIES),
                    score_threshold=_PRESIDIO_SCORE_THRESHOLD,
                )
                if results:
                    out = self._anonymizer.anonymize(
                        text=out, analyzer_results=results
                    ).text
                    hits += len(results)
            except Exception:
                pass
        return out, hits

    def redact_payload(self, payload: Any, *, key: str | None = None) -> tuple[Any, int]:
        if isinstance(payload, str):
            # Structured identifier fields (SHAs, timestamps, refs, repo names,
            # ids) are not prose — apply only the precise secret regexes and
            # skip NER so we don't corrupt data at rest.
            use_ner = not (key is not None and _STRUCTURED_KEY_RE.search(key) is not None)
            return self.redact_text(payload, use_ner=use_ner)
        if isinstance(payload, Mapping):
            out: dict[str, Any] = {}
            total = 0
            for child_key, value in payload.items():
                redacted_value, count = self.redact_payload(
                    value, key=str(child_key)
                )
                out[child_key] = redacted_value
                total += count
            return out, total
        if isinstance(payload, list):
            results = [self.redact_payload(value, key=key) for value in payload]
            return [value for value, _ in results], sum(count for _, count in results)
        return payload, 0


_singleton: PIIRedactor | None = None


def get_redactor() -> PIIRedactor:
    global _singleton
    if _singleton is None:
        _singleton = PIIRedactor()
    return _singleton
