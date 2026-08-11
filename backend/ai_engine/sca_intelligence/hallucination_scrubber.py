# SCA v2.5 - Spec §4 Hallucination scrubber
from __future__ import annotations

import os
import re
from dataclasses import dataclass

_CVE = re.compile(r"\bCVE-\d{4}-\d{4,7}\b", re.I)
_GHSA = re.compile(r"\bGHSA-[a-z0-9]{4}-[a-z0-9]{4}-[a-z0-9]{4}\b", re.I)
_PKG_AT_VER = re.compile(r"\b([a-zA-Z0-9_./@-]+)@([\w.+\-]+)\b")

_THRESHOLD = float(os.getenv("SCA_AI_HALLUCINATION_REDACTION_THRESHOLD", "0.30"))


@dataclass
class ScrubResult:
    text: str
    redaction_applied: bool
    drop: bool


def scrub(
    text: str,
    *,
    allowed_advisory_ids: set[str],
    allowed_package_names: set[str],
) -> ScrubResult:
    total = 0
    unverified = 0
    allowed_advisories_upper = {a.upper() for a in allowed_advisory_ids}

    def _check_id(match: re.Match[str]) -> str:
        nonlocal total, unverified
        total += 1
        token = match.group(0)
        if token.upper() in allowed_advisories_upper:
            return token
        unverified += 1
        return "[unverified]"

    def _check_pkg(match: re.Match[str]) -> str:
        nonlocal total, unverified
        total += 1
        name = match.group(1)
        if name in allowed_package_names or any(allowed.endswith(":" + name) for allowed in allowed_package_names):
            return match.group(0)
        unverified += 1
        return f"[unverified]@{match.group(2)}"

    out = _CVE.sub(_check_id, text)
    out = _GHSA.sub(_check_id, out)
    out = _PKG_AT_VER.sub(_check_pkg, out)

    redacted = unverified > 0
    drop = total > 0 and (unverified / total) > _THRESHOLD
    return ScrubResult(text=out, redaction_applied=redacted, drop=drop)
