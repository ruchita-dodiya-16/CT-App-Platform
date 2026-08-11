from __future__ import annotations

from typing import Literal, TypedDict, cast

from services.mcp_security.knowledge.loader import get_triage_tree

TriageLeaf = Literal["tp", "fp1", "fp2", "fp3", "ar1", "ar2"]

_LEAF_REASONS: dict[TriageLeaf, str] = {
    "tp": "True positive — surface to model",
    "fp1": "False positive — not production-reachable",
    "fp2": "False positive — code path unreachable / dead code",
    "fp3": "False positive — no user-controlled input",
    "ar1": "Accepted risk — mitigations present",
    "ar2": "Accepted risk — business-accepted",
}


class TriageInput(TypedDict):
    category: str
    where: str
    pre_scan_signals: dict
    repo_signals: dict
    e8_signals: dict
    is_production_critical: bool


class TriageResult(TypedDict):
    leaf: TriageLeaf
    keep: bool
    reason: str
    gate_path: list[str]


# Categories whose validity genuinely depends on attacker-controlled input
# reaching a sink (injection / tampering style). For these, "no user-controlled
# input" (fp3) is a legitimate false-positive reason. For every OTHER category
# — secrets in code, weak crypto, SSRF egress, insecure logging, CORS, missing
# rate limit, etc. — the vulnerability exists regardless of request input, so we
# must NOT drop it at the G3 gate. Gating those on a single whole-diff
# user_controlled_input signal silently passed real findings (verdict=ok,
# findings=0). See triage_tree.yaml G3_user_controlled_input.
_INPUT_DRIVEN_CATEGORIES: frozenset[str] = frozenset(
    {
        "input_tampering",
        "broken_object_auth",
        "client_trusted_calc",
        "prompt_injection",
        "context_confusion",
    }
)


def _resolve_predicate(question_id: str, candidate: TriageInput) -> bool:
    signals = candidate["pre_scan_signals"]
    if question_id == "production_reachable":
        return bool(signals.get("production_reachable", True))
    if question_id == "code_path_reachable":
        return not bool(signals.get("dead_code"))
    if question_id == "user_controlled_input":
        category = str(candidate.get("category") or "").lower()
        # Non-input categories are never dismissed for "no user input".
        if category not in _INPUT_DRIVEN_CATEGORIES:
            return True
        if bool(signals.get("user_controlled_input", False)):
            return True
        # A raw SQL string concatenation that is not ORM-parameterized implies
        # attacker-reachable input even when the coarse request.* regex missed
        # the specific sink — keep the finding rather than silently dropping it.
        if bool(signals.get("sql_concat_detected")) and not bool(
            signals.get("orm_parameterized")
        ):
            return True
        return False
    if question_id == "mitigations_present":
        return bool(signals.get("mitigations_present", False))
    if question_id == "business_accepted":
        return bool(signals.get("business_accepted", False))
    return False


def evaluate(candidate: TriageInput) -> TriageResult:
    tree = get_triage_tree()
    current = next(iter(tree.keys()))
    gate_path: list[str] = []
    while current in tree:
        gate = tree[current]
        gate_path.append(gate.id)
        current = gate.on_yes if _resolve_predicate(gate.question, candidate) else gate.on_no
    leaf = cast(TriageLeaf, current)
    return {
        "leaf": leaf,
        "keep": leaf == "tp",
        "reason": _LEAF_REASONS[leaf],
        "gate_path": gate_path,
    }
