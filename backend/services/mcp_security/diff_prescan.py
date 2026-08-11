from __future__ import annotations

import re
from typing import TypedDict


class PreScanSignals(TypedDict):
    framework_hint: str
    secrets_detected: list[dict]
    sql_concat_detected: bool
    orm_parameterized: bool
    bearer_auth_in_diff: bool
    cookie_auth_in_diff: bool
    user_controlled_input: bool
    object_id_in_path: bool
    state_mutation: bool
    external_http_call: bool
    file_paths: list[str]
    hunks: list[dict]
    weak_hash_detected: bool
    audit_log_mutation_detected: bool


_FILE_RE = re.compile(r"^\+\+\+\s+[ab]/(.+)$", re.MULTILINE)
_HUNK_RE = re.compile(r"^@@ .* @@.*$", re.MULTILINE)
_DIFF_HEADER_RE = re.compile(r"^diff --git a/(.+?) b/(.+?)$")


def _framework_hint(diff: str) -> str:
    lowered = diff.lower()
    if "fastapi" in lowered or "depends(" in lowered or "@router." in lowered:
        return "fastapi"
    if "express" in lowered or "router." in lowered:
        return "express"
    if "flask" in lowered:
        return "flask"
    if "django" in lowered:
        return "django"
    if "nestjs" in lowered:
        return "nestjs"
    if "spring" in lowered or "@preauthorize" in lowered:
        return "spring"
    return "unknown"


def _secret_hits(diff: str) -> list[dict]:
    patterns = [
        ("email", re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")),
        ("aws_key", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
        ("jwt", re.compile(r"\beyJ[A-Za-z0-9_\-]+\.[A-Za-z0-9_\-]+\.[A-Za-z0-9_\-]+\b")),
        ("api_key", re.compile(r"\bsk-[A-Za-z0-9]{20,}\b")),
        (
            "api_key_assignment",
            re.compile(r"(api[_-]?key|secret)[\"'\s:=]+[A-Za-z0-9/_+=-]{12,}", re.IGNORECASE),
        ),
        ("bearer_token", re.compile(r"\bBearer\s+[A-Za-z0-9._\-]{16,}\b")),
        ("private_key", re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----")),
        ("ipv4", re.compile(r"\b\d{1,3}(?:\.\d{1,3}){3}\b")),
    ]
    hits: list[dict] = []
    current_file = "unknown"
    for index, line in enumerate(diff.splitlines(), start=1):
        match = _FILE_RE.match(line)
        if match:
            current_file = match.group(1)
        for kind, pattern in patterns:
            if pattern.search(line):
                hits.append({"where": f"{current_file}:L{index}", "kind": kind})
    return hits


def _split_hunks(diff: str, file_paths: list[str]) -> list[dict]:
    current_file = file_paths[0] if file_paths else "unknown"
    current_header = ""
    current_lines: list[str] = []
    hunks: list[dict] = []

    def _flush_current_hunk() -> None:
        nonlocal current_header, current_lines
        if current_header:
            hunks.append({"header": current_header, "lines": current_lines, "file": current_file})
            current_header = ""
            current_lines = []

    for line in diff.splitlines():
        diff_header_match = _DIFF_HEADER_RE.match(line)
        if diff_header_match:
            _flush_current_hunk()
            current_file = diff_header_match.group(2)
            continue
        file_match = _FILE_RE.match(line)
        if file_match:
            _flush_current_hunk()
            current_file = file_match.group(1)
            continue
        if _HUNK_RE.match(line):
            _flush_current_hunk()
            current_header = line
            current_lines = []
        elif current_header:
            current_lines.append(line)
    _flush_current_hunk()
    return hunks


_WEAK_HASH_RE = re.compile(
    r"(md5|sha[\s_-]?1)\b.{0,80}(password|passwd|secret|credential|token|hash)"
    r"|(password|passwd|secret|credential|token|hash).{0,80}\b(md5|sha[\s_-]?1)\b",
    re.IGNORECASE,
)

_AUDIT_MUTATION_RE = re.compile(
    r"\b(update|delete)\b.{0,120}\b(audit[_\-]?log|auditlog|audit[_\-]?trail|audit[_\-]?record)\b"
    r"|\b(audit[_\-]?log|auditlog|audit[_\-]?trail|audit[_\-]?record)\b.{0,120}\b(update|delete)\b",
    re.IGNORECASE,
)


def scan(diff: str) -> PreScanSignals:
    lowered = diff.lower()
    file_paths = _FILE_RE.findall(diff)

    weak_hash_detected = bool(_WEAK_HASH_RE.search(diff))
    audit_log_mutation_detected = bool(_AUDIT_MUTATION_RE.search(diff))

    # When a weak hash is used for passwords the plain-text password IS user
    # input — force user_controlled_input=True so the triage tree does not
    # classify the finding as fp3 ("no user-controlled input") and silently drop it.
    user_controlled_input = (
        bool(re.search(r"(request\.(json|form|args)|req\.(body|params|query)|\{[a-z_]*id\})", lowered))
        or weak_hash_detected
    )

    signals: dict = {
        "framework_hint": _framework_hint(diff),
        "secrets_detected": _secret_hits(diff),
        "sql_concat_detected": bool(re.search(r"(select|update|insert|delete).*(\+|f\")", lowered)),
        "orm_parameterized": bool(re.search(r"\.(filter|where)\(.*(==|eq\(|and\()", diff)),
        "bearer_auth_in_diff": "authorization" in lowered and "bearer" in lowered,
        "cookie_auth_in_diff": "set-cookie" in lowered or "httponly" in lowered or "samesite" in lowered,
        "user_controlled_input": user_controlled_input,
        "object_id_in_path": bool(re.search(r"(\{[a-z_]+_?id\}|/:[a-z_]+_?id\b)", lowered)),
        "state_mutation": bool(re.search(r"\b(post|put|patch|delete)\b|status\s*=|\.commit\(", lowered)),
        "external_http_call": bool(re.search(r"\b(requests\.|httpx\.|fetch\(|axios\.|urllib|resttemplate)\b", lowered)),
        "file_paths": file_paths,
        "hunks": _split_hunks(diff, file_paths),
        "weak_hash_detected": weak_hash_detected,
        "audit_log_mutation_detected": audit_log_mutation_detected,
        "production_reachable": True,
        "dead_code": False,
        "mitigations_present": bool(
            re.search(r"(owner_id|patient_id|current_user|auditlog|rate[_-]?limit|csrf|allowed_hosts)", lowered)
        ),
        "business_accepted": False,
        "internal_only_endpoint": "internal" in lowered and "router" in lowered,
        "logged_value_kind": "password_hash" if re.search(r"log.*password[_-]?hash", lowered) else "",
    }
    return signals
