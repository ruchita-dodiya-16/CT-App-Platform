"""Query-time PII masker.

Two layers:
  1. Presidio — broad NER-driven detection (PERSON, EMAIL_ADDRESS, PHONE,
     CREDIT_CARD, IBAN, US_SSN, ...). Only loaded if Presidio is installed.
  2. Custom rules — specific patterns we know we generate but NEVER want to
     leak (Bearer tokens, API keys, base64 cert blobs, sensitive paths).

Used at:
  - Extractor pre-emit (`_framework.pii_gate`)
  - Brain API response shaping for non-admin callers
  - Slack `/ask-brain` answer rendering
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from typing import Any

# Presidio is optional — extractors require it; the API has a fallback.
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

# Presidio NER is restricted to high-precision entities that are real PII.
# Engineering signal (ORGANIZATION names, URLs, file paths, PERSON handles used
# as code authors) must survive redaction so Brain API responses remain useful
# to developers reading them through MCP tools or the dashboard.
#
# IMPORTANT: MEDICAL_LICENSE / US_PASSPORT / US_DRIVER_LICENSE were removed.
# Their recognizers have loose numeric/alphanumeric patterns that matched
# commit SHAs, ISO timestamps, git refs and repo names and corrupted them at
# rest (e.g. a SHA became "<US_DRIVER_LICENSE>"). Do not re-add them without a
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
# PII). Skip NER entirely on these and only apply the precise secret regexes,
# so timestamps / SHAs / refs / repo names / ids survive intact.
_STRUCTURED_KEY_RE = re.compile(
    r"(^|_)(sha|commit|commit_sha|hash|merge_commit_sha|ref|refs|branch|tag|"
    r"repo|repo_full_name|repository|url|uri|href|id|atom_id|change_id|"
    r"node_id|version|revision|timestamp|created_at|updated_at|event_time|"
    r"completed_at|merged_at|first_seen_at|last_seen_at|granted_at|date|time)$",
    re.IGNORECASE,
)


class PIIRedactor:
    """Lightweight redactor; safe for hot paths.

    `redact_text(s)` returns (redacted, hits_count).
    `redact_payload(d)` walks dicts/lists/strings, returns (redacted, hits).
    """

    def __init__(self, *, use_presidio: bool = True) -> None:
        self._presidio_enabled = use_presidio and _PRESIDIO_AVAILABLE
        if self._presidio_enabled:
            # Use the small spaCy model (~12MB) which is baked into the
            # brain-api image. The default `en_core_web_lg` is 400MB and
            # would be downloaded on first request, blocking POSTs for
            # several minutes. The small model is sufficient for the
            # NER cases Presidio relies on (PERSON, EMAIL, etc.).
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
                # If the small model isn't available, disable Presidio entirely
                # rather than letting it auto-download the large model.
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
                    entities=_PII_NER_ENTITIES,
                    score_threshold=_PII_NER_SCORE_THRESHOLD,
                )
                if results:
                    out = self._anonymizer.anonymize(
                        text=out, analyzer_results=results
                    ).text
                    hits += len(results)
            except Exception:
                # Never let Presidio crashes break a hot path.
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
            for k, v in payload.items():
                rv, n = self.redact_payload(v, key=str(k))
                out[k] = rv
                total += n
            return out, total
        if isinstance(payload, list):
            results = [self.redact_payload(v, key=key) for v in payload]
            return [r[0] for r in results], sum(r[1] for r in results)
        return payload, 0


_singleton: PIIRedactor | None = None


def get_redactor() -> PIIRedactor:
    global _singleton
    if _singleton is None:
        _singleton = PIIRedactor()
    return _singleton
