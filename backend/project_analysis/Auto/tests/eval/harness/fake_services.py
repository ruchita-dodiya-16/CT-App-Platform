"""Fake / stub services for the AutoFix eval harness.

This module provides:

1. **Evidence profiles** — ``EvidenceSummary`` instances that represent
   different Context Graph evidence scenarios without importing KG.
2. **Fake LLM gateway factory** — wires ``FakeLLMGateway`` for eval cases
   that need to exercise the LLM path in a deterministic, offline way.

Evidence profiles
-----------------
The profile name matches ``EvalCase.evidence_profile``.  Profiles that use
``source="eval_fake"`` will trigger evidence-based policy gates; the
``"stub"`` profile passes through unchanged (gates skipped per policy).

Shape exactly matches ``project_analysis.Auto.policy.contracts.EvidenceSummary``.
No KG / Context Graph imports anywhere in this file.

Future Context Graph integration
---------------------------------
When Developer 1 / Context Graph becomes available, replace the ``eval_fake``
profiles with real ``EvidenceSummary`` instances built from live graph data.
The eval harness runner already accepts an ``evidence`` kwarg; no other
changes to the harness are needed.
"""

from __future__ import annotations

from typing import Any

# EvidenceSummary lives in policy.contracts (D2-T4).
# Import lazily so this module can be imported even when the policy package
# is not yet on the path (unit tests of harness contracts only).
_EVIDENCE_SUMMARY_TYPE: type | None = None


def _get_evidence_summary_class() -> type:
    global _EVIDENCE_SUMMARY_TYPE  # noqa: PLW0603
    if _EVIDENCE_SUMMARY_TYPE is None:
        from project_analysis.Auto.policy.contracts import EvidenceSummary  # noqa: PLC0415

        _EVIDENCE_SUMMARY_TYPE = EvidenceSummary
    return _EVIDENCE_SUMMARY_TYPE


# ---------------------------------------------------------------------------
# Evidence profile registry
# ---------------------------------------------------------------------------

# Maps profile name → kwargs for EvidenceSummary constructor.
_PROFILES: dict[str, dict[str, Any]] = {
    # Default: no real evidence; evaluators skip all evidence-based gates.
    "stub": {
        "partial": True,
        "source": "stub",
    },
    # File has tests and an owner; evidence-based Tier-1 gates can pass.
    "tests_owner_present": {
        "has_tests": True,
        "has_owner": True,
        "partial": False,
        "source": "eval_fake",
    },
    # No test coverage; evidence gate blocks Tier-1 when the policy
    # requires tests.
    "no_tests": {
        "has_tests": False,
        "has_owner": True,
        "partial": False,
        "source": "eval_fake",
    },
    # Hot path without tests; combined gate prevents unsafe auto-apply.
    "hot_path_no_tests": {
        "is_hot_path": True,
        "has_tests": False,
        "partial": False,
        "source": "eval_fake",
    },
    # Recent security incidents recorded; extra caution required.
    "recent_incidents": {
        "recent_incidents": True,
        "has_tests": True,
        "partial": False,
        "source": "eval_fake",
    },
}


def get_evidence_profile(name: str) -> Any:
    """Return an ``EvidenceSummary`` for the named profile.

    Parameters
    ----------
    name:
        One of the keys in ``_PROFILES``.  Falls back to ``"stub"`` when
        the name is unrecognised (with a warning).
    """
    if name not in _PROFILES:
        import warnings  # noqa: PLC0415

        warnings.warn(
            f"Unknown evidence profile '{name}'; falling back to 'stub'.",
            stacklevel=2,
        )
        name = "stub"

    ES = _get_evidence_summary_class()
    return ES(**_PROFILES[name])


def list_profile_names() -> list[str]:
    """Return all registered evidence profile names."""
    return list(_PROFILES.keys())


def fake_brain_context_for_finding(finding: dict[str, Any] | None = None) -> dict[str, Any]:
    """Return deterministic plain Brain context for AutoFix benchmark runs."""
    finding = finding or {}
    title = str(finding.get("title") or "security finding")
    return {
        "prompt_context": {
            "policies": [
                {
                    "atom_id": "eval-policy-authz",
                    "type": "decision",
                    "summary": "Prefer existing security helpers and keep fixes narrowly scoped.",
                }
            ],
            "threats": [
                {
                    "atom_id": "eval-threat-route",
                    "type": "threat",
                    "summary": f"Validated finding context for {title[:120]}.",
                }
            ],
            "prior_fixes": [
                {
                    "atom_id": "eval-fix-pattern",
                    "type": "code",
                    "summary": "Prior successful AutoFix patches changed only the vulnerable line or route.",
                }
            ],
            "related_files": [],
            "guidance_summary": "Use the smallest safe patch that satisfies validation.",
        },
        "evidence": {
            "has_tests": True,
            "has_owner": True,
            "is_hot_path": False,
            "recent_incidents": [],
            "dependencies": ["eval-service"],
        },
        "cite_atom_ids": ["eval-policy-authz", "eval-threat-route", "eval-fix-pattern"],
        "source": "eval_fake_brain",
    }


# ---------------------------------------------------------------------------
# Fake LLM gateway factory
# ---------------------------------------------------------------------------


def make_fake_llm_gateway(default_patch: str = "") -> Any:
    """Return a ``FakeLLMGateway`` for deterministic LLM eval cases.

    When ``default_patch`` is empty the gateway returns no candidates
    (simulates the LLM producing nothing useful).

    Parameters
    ----------
    default_patch:
        A unified-diff string to return as the default scripted response.
        Leave empty to simulate an unproductive LLM call.
    """
    from project_analysis.Auto.llm.fake_gateway import FakeLLMGateway  # noqa: PLC0415

    return FakeLLMGateway(default_patch=default_patch)


def make_noop_sandbox() -> Any:
    """Return a ``NoopSandboxRunner`` for deterministic probe-free eval runs."""
    from project_analysis.Auto.validators import NoopSandboxRunner  # noqa: PLC0415

    return NoopSandboxRunner()
