"""LLM gateway abstraction.

Protocol + LiteLLMGateway implementation.
LiteLLM is imported lazily so tests that don't have it installed still pass.
Never logs API keys, never leaks credentials.

AutoFix policy: all patch and simulation calls must use Anthropic Claude Sonnet.
The model is resolved by LLMConfig.from_env() before the gateway is constructed,
so callers must always pass an explicit model string when provider=litellm.
Gemini and OpenAI models must NOT be used for AutoFix repair or simulation agents.
"""

from __future__ import annotations

import json
import logging
import os
import re
import threading
import time
from typing import Any, Protocol, runtime_checkable

from project_analysis.Auto.llm.config import normalize_litellm_model
from project_analysis.Auto.llm.json_parse import parse_llm_json_object
from project_analysis.Auto.llm.contracts import (
    LLMFixCandidate,
    LLMFixRequest,
    LLMRepairRequest,
    LLMResponse,
    LLMUsage,
)

logger = logging.getLogger(__name__)

_SAFE_MODEL_RE = re.compile(r"[^a-zA-Z0-9_./-]")

# Fallback used when a LiteLLMGateway is constructed with an empty model string.
# Should not normally trigger because LLMConfig.from_env() always resolves a model
# when provider=litellm — this is a last-resort safety net.
_AUTOFIX_FALLBACK_MODEL = "anthropic/claude-sonnet-4-20250514"


def _get_llm_concurrency() -> int:
    try:
        return max(1, int(os.environ.get("AUTOFIX_LLM_CONCURRENCY", "5").strip() or "5"))
    except (ValueError, TypeError):
        return 5


# Module-level semaphore — lazily initialised on first LLM call.
# Limits simultaneous inflight LLM calls across all parallel finding workers.
_LLM_SEMAPHORE: threading.Semaphore | None = None
_LLM_SEMAPHORE_LOCK = threading.Lock()


def _get_llm_semaphore() -> threading.Semaphore:
    global _LLM_SEMAPHORE
    if _LLM_SEMAPHORE is None:
        with _LLM_SEMAPHORE_LOCK:
            if _LLM_SEMAPHORE is None:
                _LLM_SEMAPHORE = threading.Semaphore(_get_llm_concurrency())
    return _LLM_SEMAPHORE


def _acquire_llm_semaphore(deadline: float | None = None, min_remaining: float = 15.0) -> bool:
    """Acquire the LLM concurrency semaphore, respecting an optional SLA deadline.

    Returns True if acquired, False if the deadline does not allow us to wait.
    A ``min_remaining`` buffer (seconds) ensures we don't start a new LLM call
    that will certainly exceed the deadline.
    """
    sem = _get_llm_semaphore()
    if deadline is None:
        sem.acquire()
        return True
    remaining = deadline - time.monotonic()
    if remaining < min_remaining:
        return False
    # Block for at most (remaining - min_remaining) seconds.
    wait_timeout = max(0.1, remaining - min_remaining)
    acquired = sem.acquire(timeout=wait_timeout)
    return acquired


@runtime_checkable
class LLMGateway(Protocol):
    """Protocol that all LLM gateway implementations must satisfy."""

    def generate_fix(self, request: LLMFixRequest, prompt: str, prompt_version: str = "") -> LLMResponse:
        """Generate N fix candidates for the given request."""
        ...

    def repair_fix(self, request: LLMRepairRequest, prompt: str, prompt_version: str = "") -> LLMResponse:
        """Attempt to repair a failed candidate using validator feedback."""
        ...

    def rank_candidates(
        self,
        request: LLMFixRequest,
        candidates: list[LLMFixCandidate],
        prompt: str,
        prompt_version: str = "",
    ) -> LLMResponse:
        """Ask the model to rank/select the best candidate."""
        ...

    def complete_json(
        self,
        prompt: str,
        *,
        purpose: str = "",
        system_prompt: str = "",
        deadline: float | None = None,
    ) -> LLMResponse:
        """Generic JSON-mode completion.

        Used by patch_agent and simulation_agent to share one gateway
        object with separate prompt/purpose identifiers.  The ``purpose``
        string is surfaced in response metadata for audit logging.
        The optional ``deadline`` is a ``time.monotonic()`` value; when set
        the semaphore acquire and the LLM call respect the SLA deadline.
        """
        ...

    def health(self) -> dict[str, Any]:
        """Return gateway health/status dict."""
        ...


class LiteLLMGateway:
    """Gateway backed by LiteLLM.

    litellm is imported lazily — missing litellm raises ImportError at first call,
    not at import time, so tests using FakeLLMGateway are never affected.
    API keys must be set in environment; they are never read or logged here.
    """

    def __init__(
        self,
        model: str,
        timeout: int = 60,
        max_tokens: int | None = None,
    ) -> None:
        # Sanitize model name — never log it verbatim in case it contains a key.
        # Fall back to Anthropic Sonnet (not OpenAI) when model is empty.
        sanitized = _SAFE_MODEL_RE.sub("", model) or ""
        self._model = normalize_litellm_model(sanitized) if sanitized else _AUTOFIX_FALLBACK_MODEL
        self._timeout = timeout
        self._max_tokens = max_tokens

    def generate_fix(self, request: LLMFixRequest, prompt: str, prompt_version: str = "") -> LLMResponse:
        return self._call(prompt=prompt, prompt_version=prompt_version, repair_round=0)

    def repair_fix(self, request: LLMRepairRequest, prompt: str, prompt_version: str = "") -> LLMResponse:
        return self._call(
            prompt=prompt,
            prompt_version=prompt_version,
            repair_round=request.repair_round,
        )

    def rank_candidates(
        self,
        request: LLMFixRequest,
        candidates: list[LLMFixCandidate],
        prompt: str,
        prompt_version: str = "",
    ) -> LLMResponse:
        return self._call(prompt=prompt, prompt_version=prompt_version, repair_round=0)

    def complete_json(
        self,
        prompt: str,
        *,
        purpose: str = "",
        system_prompt: str = "",
        deadline: float | None = None,
    ) -> LLMResponse:
        return self._call(
            prompt=prompt,
            prompt_version=purpose,
            repair_round=0,
            system_prompt=system_prompt,
            deadline=deadline,
        )

    def health(self) -> dict[str, Any]:
        try:
            import litellm  # noqa: F401

            return {"provider": "litellm", "model": self._model, "status": "available"}
        except ImportError:
            return {"provider": "litellm", "status": "unavailable", "error": "litellm not installed"}

    def _call(
        self,
        prompt: str,
        prompt_version: str,
        repair_round: int,
        system_prompt: str = "",
        deadline: float | None = None,
    ) -> LLMResponse:
        try:
            import litellm
        except ImportError as e:
            raise ImportError(
                "litellm is not installed. Add it to requirements.txt or use AUTOFIX_LLM_PROVIDER=fake."
            ) from e

        # Acquire the concurrency semaphore before sending any request.
        acquired = _acquire_llm_semaphore(deadline=deadline)
        if not acquired:
            raise RuntimeError("LLM semaphore timeout — SLA deadline too close to start new call")

        try:
            return self._call_with_rate_limit_retry(
                prompt=prompt,
                prompt_version=prompt_version,
                repair_round=repair_round,
                system_prompt=system_prompt,
                deadline=deadline,
                litellm=litellm,
            )
        finally:
            _get_llm_semaphore().release()

    def _call_with_rate_limit_retry(
        self,
        prompt: str,
        prompt_version: str,
        repair_round: int,
        system_prompt: str,
        deadline: float | None,
        litellm: Any,
    ) -> LLMResponse:
        _system = system_prompt or (
            "You are a security patch generator. "
            "Always respond with valid JSON only. "
            "Never include prose, markdown, or code blocks outside JSON."
        )
        messages = [
            {"role": "system", "content": _system},
            {"role": "user", "content": prompt},
        ]

        _max_retries = 2
        _backoff = 3.0
        last_exc: Exception | None = None
        response: Any = None

        for attempt in range(_max_retries + 1):
            if deadline is not None and time.monotonic() > deadline - 5:
                raise RuntimeError("LLM call aborted — SLA deadline too close")
            try:
                kwargs: dict[str, Any] = {
                    "model": self._model,
                    "messages": messages,
                    "timeout": self._timeout,
                    "response_format": {"type": "json_object"},
                }
                if self._max_tokens is not None and self._max_tokens > 0:
                    kwargs["max_tokens"] = self._max_tokens
                response = litellm.completion(**kwargs)
                last_exc = None
                break
            except Exception as exc:
                last_exc = exc
                exc_name = type(exc).__name__.lower()
                # Only retry on rate-limit / transient errors.
                if "ratelimit" in exc_name or "rateerror" in exc_name or "429" in str(exc):
                    if attempt < _max_retries:
                        sleep_time = _backoff * (2 ** attempt)
                        if deadline is not None:
                            remaining = deadline - time.monotonic()
                            sleep_time = min(sleep_time, max(0, remaining - 10))
                        if sleep_time > 0:
                            logger.warning("LLM rate limit hit — retrying in %.1fs (attempt %d)", sleep_time, attempt + 1)
                            time.sleep(sleep_time)
                        continue
                logger.warning("LiteLLM call failed: %s", type(exc).__name__)
                raise

        if last_exc is not None:
            raise last_exc
        if response is None:
            raise RuntimeError("LLM call did not complete — deadline expired or no attempts")

        raw_text = ""
        finish_reason = None
        usage = LLMUsage()

        try:
            choice = response.choices[0]
            raw_text = choice.message.content or ""
            finish_reason = str(choice.finish_reason or "")
        except Exception:
            pass

        try:
            u = response.usage
            usage = LLMUsage(
                prompt_tokens=int(u.prompt_tokens or 0),
                completion_tokens=int(u.completion_tokens or 0),
                total_tokens=int(u.total_tokens or 0),
            )
        except Exception:
            pass

        model_name = ""
        try:
            model_name = str(response.model or self._model)
        except Exception:
            model_name = self._model

        candidates = _parse_candidates(raw_text, model=model_name, prompt_version=prompt_version)

        return LLMResponse(
            candidates=candidates,
            raw_response=raw_text,
            model=model_name,
            usage=usage,
            finish_reason=finish_reason,
        )


def _parse_candidates(
    raw: str,
    model: str,
    prompt_version: str,
    repair_round: int = 0,
) -> list[LLMFixCandidate]:
    """Parse raw JSON text into a list of LLMFixCandidate objects.

    Returns empty list on any parse failure — callers must handle empty gracefully.
    """
    if not raw or not raw.strip():
        return []

    data = parse_llm_json_object(raw)
    if data is None:
        logger.warning("LLM response is not valid JSON")
        return []

    raw_candidates = data.get("candidates", [])
    if isinstance(data.get("patch_unified_diff"), str) or isinstance(data.get("unified_diff"), str):
        # Single-candidate flat format (legacy or patch_agent v1 schema).
        raw_candidates = [data]

    if not isinstance(raw_candidates, list):
        return []

    result = []
    for idx, raw_c in enumerate(raw_candidates):
        if not isinstance(raw_c, dict):
            continue
        patch = (
            raw_c.get("patch_unified_diff")
            or raw_c.get("unified_diff")
            or raw_c.get("diff")
            or ""
        )
        if not isinstance(patch, str) or not patch.strip():
            continue
        explanation = str(raw_c.get("explanation", "")).strip()
        confidence_raw = raw_c.get("confidence", 0.0)
        try:
            confidence = max(0.0, min(1.0, float(confidence_raw)))
        except (TypeError, ValueError):
            confidence = 0.0

        files_touched = raw_c.get("files_touched", [])
        if not isinstance(files_touched, list):
            files_touched = []

        risk_notes = raw_c.get("risk_notes", [])
        if not isinstance(risk_notes, list):
            risk_notes = []

        assumptions = raw_c.get("assumptions", [])
        if not isinstance(assumptions, list):
            assumptions = []

        import hashlib

        cid = "cand_" + hashlib.sha256(f"{idx}:{patch}".encode()).hexdigest()[:16]

        result.append(
            LLMFixCandidate(
                candidate_id=cid,
                patch_unified_diff=patch,
                explanation=explanation,
                files_touched=[str(f) for f in files_touched if f],
                risk_notes=[str(r) for r in risk_notes if r],
                assumptions=[str(a) for a in assumptions if a],
                confidence=confidence,
                model=model,
                prompt_version=prompt_version,
                repair_round=repair_round,
            )
        )
    return result
