"""Deterministic FakeLLMGateway for tests.

Accepts scripted responses and can simulate:
- Malformed JSON output
- Timeout / exception
- Budget exceeded (empty candidates)
- Empty response
- Repair success / failure scenarios

Never touches the network. All responses are deterministic.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any

from project_analysis.Auto.llm.contracts import (
    LLMFixCandidate,
    LLMFixRequest,
    LLMRepairRequest,
    LLMResponse,
    LLMUsage,
)
from project_analysis.Auto.llm.gateway import _parse_candidates


class FakeGatewayError(Exception):
    """Raised by FakeLLMGateway to simulate provider errors."""


@dataclass
class ScriptedResponse:
    """A pre-scripted response for FakeLLMGateway."""

    raw_json: str | None = None
    """If set, returned as raw JSON text (may be invalid to simulate malformed responses)."""

    candidates: list[dict[str, Any]] = field(default_factory=list)
    """Pre-built candidate dicts. Ignored if raw_json is set."""

    raise_error: Exception | None = None
    """If set, this exception is raised when the response is consumed."""

    usage: LLMUsage = field(default_factory=LLMUsage)
    model: str = "fake-model"
    finish_reason: str = "stop"


class FakeLLMGateway:
    """Deterministic gateway for tests.

    Pass `scripted_responses` as a queue; each call pops the front.
    If the queue is empty, a default minimal response is returned.

    All call types (generate_fix, repair_fix, rank_candidates, complete_json)
    draw from the same queue so test scripts can interleave patch and
    simulation responses naturally.
    """

    def __init__(
        self,
        scripted_responses: list[ScriptedResponse] | None = None,
        default_patch: str = "",
        default_model: str = "fake-model",
    ) -> None:
        self._queue: list[ScriptedResponse] = list(scripted_responses or [])
        self._default_patch = default_patch
        self._default_model = default_model
        self._call_count = 0
        self._generate_calls: list[dict[str, Any]] = []
        self._repair_calls: list[dict[str, Any]] = []
        self._complete_json_calls: list[dict[str, Any]] = []

    def generate_fix(self, request: LLMFixRequest, prompt: str, prompt_version: str = "") -> LLMResponse:
        self._generate_calls.append({"request": request, "prompt_len": len(prompt)})
        resp = self._next_response()
        if resp.raise_error:
            raise resp.raise_error
        return self._make_response(resp, prompt_version=prompt_version)

    def repair_fix(self, request: LLMRepairRequest, prompt: str, prompt_version: str = "") -> LLMResponse:
        self._repair_calls.append({"request": request, "round": request.repair_round})
        resp = self._next_response()
        if resp.raise_error:
            raise resp.raise_error
        return self._make_response(resp, prompt_version=prompt_version, repair_round=request.repair_round)

    def rank_candidates(
        self,
        request: LLMFixRequest,
        candidates: list[LLMFixCandidate],
        prompt: str,
        prompt_version: str = "",
    ) -> LLMResponse:
        resp = self._next_response()
        if resp.raise_error:
            raise resp.raise_error
        return self._make_response(resp, prompt_version=prompt_version)

    def complete_json(
        self,
        prompt: str,
        *,
        purpose: str = "",
        system_prompt: str = "",
        deadline: float | None = None,
    ) -> LLMResponse:
        self._complete_json_calls.append({"prompt_len": len(prompt), "purpose": purpose})
        resp = self._next_response()
        if resp.raise_error:
            raise resp.raise_error
        return self._make_response(resp, prompt_version=purpose)

    def health(self) -> dict[str, Any]:
        return {"provider": "fake", "model": self._default_model, "status": "ok"}

    # --- State inspection helpers (for tests) ---

    @property
    def call_count(self) -> int:
        return self._call_count

    @property
    def generate_call_count(self) -> int:
        return len(self._generate_calls)

    @property
    def repair_call_count(self) -> int:
        return len(self._repair_calls)

    @property
    def complete_json_call_count(self) -> int:
        return len(self._complete_json_calls)

    @property
    def complete_json_calls(self) -> list[dict[str, Any]]:
        return list(self._complete_json_calls)

    def remaining_scripted(self) -> int:
        return len(self._queue)

    # --- Internal helpers ---

    def _next_response(self) -> ScriptedResponse:
        self._call_count += 1
        if self._queue:
            return self._queue.pop(0)
        # Default: return a single valid minimal response
        return _make_default_response(self._default_patch, self._default_model)

    def _make_response(
        self,
        scripted: ScriptedResponse,
        prompt_version: str = "",
        repair_round: int = 0,
    ) -> LLMResponse:
        model = scripted.model

        if scripted.raw_json is not None:
            raw = scripted.raw_json
            candidates = _parse_candidates(raw, model=model, prompt_version=prompt_version, repair_round=repair_round)
        else:
            candidates = []
            for idx, c_dict in enumerate(scripted.candidates):
                patch = c_dict.get("patch_unified_diff") or c_dict.get("diff") or ""
                if not patch:
                    continue
                import hashlib

                cid = "cand_" + hashlib.sha256(f"fake:{idx}:{patch}".encode()).hexdigest()[:16]
                candidates.append(
                    LLMFixCandidate(
                        candidate_id=cid,
                        patch_unified_diff=patch,
                        explanation=str(c_dict.get("explanation", "")),
                        files_touched=list(c_dict.get("files_touched", [])),
                        risk_notes=list(c_dict.get("risk_notes", [])),
                        assumptions=list(c_dict.get("assumptions", [])),
                        confidence=float(c_dict.get("confidence", 0.75)),
                        model=model,
                        prompt_version=prompt_version,
                        repair_round=repair_round,
                    )
                )
            raw = json.dumps({"candidates": scripted.candidates})

        return LLMResponse(
            candidates=candidates,
            raw_response=raw,
            model=model,
            usage=scripted.usage,
            finish_reason=scripted.finish_reason,
        )


def _make_default_response(patch: str, model: str) -> ScriptedResponse:
    if not patch:
        # Return empty (no candidates)
        return ScriptedResponse(raw_json='{"candidates": []}', model=model)
    return ScriptedResponse(
        candidates=[
            {
                "patch_unified_diff": patch,
                "explanation": "Minimal security fix",
                "confidence": 0.75,
                "files_touched": [],
                "risk_notes": [],
                "assumptions": [],
            }
        ],
        model=model,
        usage=LLMUsage(prompt_tokens=100, completion_tokens=50, total_tokens=150),
    )


# --- Convenience factory functions for common test scenarios ---


def malformed_json_response() -> ScriptedResponse:
    """Simulate a provider returning invalid JSON."""
    return ScriptedResponse(raw_json="this is not json {{{", model="fake-model")


def empty_response() -> ScriptedResponse:
    """Simulate a provider returning no candidates."""
    return ScriptedResponse(raw_json='{"candidates": []}', model="fake-model")


def timeout_response() -> ScriptedResponse:
    """Simulate a provider timeout."""
    return ScriptedResponse(raise_error=TimeoutError("LLM call timed out"))


def error_response(msg: str = "Provider error") -> ScriptedResponse:
    """Simulate a provider generic error."""
    return ScriptedResponse(raise_error=FakeGatewayError(msg))


def patch_response(
    patch: str,
    explanation: str = "Fix applied",
    confidence: float = 0.8,
    model: str = "fake-model",
    files_touched: list[str] | None = None,
    assumptions: list[str] | None = None,
) -> ScriptedResponse:
    """Simulate a successful single-patch response."""
    return ScriptedResponse(
        candidates=[
            {
                "patch_unified_diff": patch,
                "explanation": explanation,
                "confidence": confidence,
                "files_touched": files_touched or [],
                "risk_notes": [],
                "assumptions": assumptions or [],
            }
        ],
        model=model,
        usage=LLMUsage(prompt_tokens=200, completion_tokens=100, total_tokens=300),
    )


def simulation_verdict_response(
    *,
    fixes_finding: bool = True,
    behavior_preserved: bool = True,
    security_improved: bool = True,
    may_break_code: bool = False,
    tier1_safe: bool = True,
    confidence: float = 0.9,
    risks: list[str] | None = None,
    reasoning: str = "Patch is minimal and correct.",
    model: str = "fake-model",
) -> ScriptedResponse:
    """Simulate a SimulationAgent JSON verdict response."""
    verdict = "pass" if tier1_safe and not may_break_code else ("doubtful" if not may_break_code else "fail")
    payload = {
        "fixes_finding": fixes_finding,
        "behavior_preserved": behavior_preserved,
        "security_improved": security_improved,
        "may_break_code": may_break_code,
        "tier1_safe": tier1_safe,
        "confidence": confidence,
        "risks": risks or [],
        "reasoning": reasoning,
        "verdict": verdict,
    }
    return ScriptedResponse(
        raw_json=json.dumps(payload),
        model=model,
        usage=LLMUsage(prompt_tokens=150, completion_tokens=80, total_tokens=230),
    )


def multi_patch_response(patches: list[str], model: str = "fake-model") -> ScriptedResponse:
    """Simulate multiple candidate patches."""
    return ScriptedResponse(
        candidates=[
            {
                "patch_unified_diff": p,
                "explanation": f"Candidate {i + 1}",
                "confidence": 0.7 + i * 0.05,
                "files_touched": [],
                "risk_notes": [],
                "assumptions": [],
            }
            for i, p in enumerate(patches)
        ],
        model=model,
        usage=LLMUsage(prompt_tokens=300, completion_tokens=200, total_tokens=500),
    )
