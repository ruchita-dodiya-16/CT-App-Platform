"""
Model pricing configuration for AI cost calculation.

Provides per-model input/output token rates (USD per 1 million tokens).
Cost formula: (input_tokens * input_rate + output_tokens * output_rate) / 1_000_000

Rates are sourced from public provider pricing pages and should be updated
when provider pricing changes. Unknown models fall back to DEFAULT_PRICING.
"""

from __future__ import annotations

from typing import Dict, Optional, Tuple

# Per-model pricing: {model_id: {"input_per_1m": float, "output_per_1m": float}}
# model_id should match what the IDE sends in the hook payload (stdinPayload.model).
MODEL_PRICING: Dict[str, Dict[str, float]] = {
    # ── Anthropic Claude ──────────────────────────────────────────────
    "claude-opus-4-5": {"input_per_1m": 15.0, "output_per_1m": 75.0},
    "claude-opus-4": {"input_per_1m": 15.0, "output_per_1m": 75.0},
    "claude-sonnet-4-5": {"input_per_1m": 3.0, "output_per_1m": 15.0},
    "claude-sonnet-4": {"input_per_1m": 3.0, "output_per_1m": 15.0},
    "claude-haiku-3-5": {"input_per_1m": 0.8, "output_per_1m": 4.0},
    "claude-haiku-3": {"input_per_1m": 0.25, "output_per_1m": 1.25},
    # Versioned aliases (as sent by Claude Code SDK)
    "claude-sonnet-4-20250514": {"input_per_1m": 3.0, "output_per_1m": 15.0},
    "claude-opus-4-20250514": {"input_per_1m": 15.0, "output_per_1m": 75.0},
    "claude-haiku-4-20250514": {"input_per_1m": 0.8, "output_per_1m": 4.0},
    # Anthropic provider-prefixed IDs (as returned by Cursor)
    "anthropic/claude-opus-4-5": {"input_per_1m": 15.0, "output_per_1m": 75.0},
    "anthropic/claude-sonnet-4-5": {"input_per_1m": 3.0, "output_per_1m": 15.0},
    "anthropic/claude-haiku-3-5": {"input_per_1m": 0.8, "output_per_1m": 4.0},
    "anthropic/claude-sonnet-4-20250514": {"input_per_1m": 3.0, "output_per_1m": 15.0},
    # ── OpenAI GPT ───────────────────────────────────────────────────
    "gpt-4o": {"input_per_1m": 2.5, "output_per_1m": 10.0},
    "gpt-4o-mini": {"input_per_1m": 0.15, "output_per_1m": 0.6},
    "gpt-4-turbo": {"input_per_1m": 10.0, "output_per_1m": 30.0},
    "gpt-4": {"input_per_1m": 30.0, "output_per_1m": 60.0},
    "gpt-3.5-turbo": {"input_per_1m": 0.5, "output_per_1m": 1.5},
    "o1": {"input_per_1m": 15.0, "output_per_1m": 60.0},
    "o1-mini": {"input_per_1m": 3.0, "output_per_1m": 12.0},
    "o3": {"input_per_1m": 10.0, "output_per_1m": 40.0},
    "o3-mini": {"input_per_1m": 1.1, "output_per_1m": 4.4},
    "openai/gpt-4o": {"input_per_1m": 2.5, "output_per_1m": 10.0},
    "openai/gpt-4o-mini": {"input_per_1m": 0.15, "output_per_1m": 0.6},
    # ── Google Gemini ────────────────────────────────────────────────
    "gemini-2.0-flash": {"input_per_1m": 0.1, "output_per_1m": 0.4},
    "gemini-1.5-pro": {"input_per_1m": 3.5, "output_per_1m": 10.5},
    "gemini-1.5-flash": {"input_per_1m": 0.075, "output_per_1m": 0.3},
    "google/gemini-2.0-flash": {"input_per_1m": 0.1, "output_per_1m": 0.4},
    # ── Mistral ──────────────────────────────────────────────────────
    "mistral-large": {"input_per_1m": 2.0, "output_per_1m": 6.0},
    "mistral-medium": {"input_per_1m": 2.7, "output_per_1m": 8.1},
    "mistral-small": {"input_per_1m": 0.2, "output_per_1m": 0.6},
    # ── Meta Llama (via providers) ────────────────────────────────────
    "meta/llama-3-70b-instruct": {"input_per_1m": 0.9, "output_per_1m": 0.9},
    "meta/llama-3-8b-instruct": {"input_per_1m": 0.2, "output_per_1m": 0.2},
}

# Fallback when model is unknown or not priced
DEFAULT_PRICING: Dict[str, float] = {"input_per_1m": 3.0, "output_per_1m": 15.0}


def get_pricing(model_id: Optional[str]) -> Dict[str, float]:
    """
    Return pricing dict for a model_id.

    Falls back to DEFAULT_PRICING for unknown models so cost is never
    silently zero — it will be an approximation instead.
    """
    if not model_id:
        return DEFAULT_PRICING
    # Exact match first
    pricing = MODEL_PRICING.get(model_id)
    if pricing:
        return pricing
    # Case-insensitive match
    lower = model_id.lower()
    for key, val in MODEL_PRICING.items():
        if key.lower() == lower:
            return val
    # Partial prefix match (e.g. "claude-sonnet-4-5-20250520" matches "claude-sonnet-4-5")
    for key, val in MODEL_PRICING.items():
        if lower.startswith(key.lower()) or key.lower().startswith(lower):
            return val
    return DEFAULT_PRICING


def compute_cost_usd(
    model_id: Optional[str],
    input_tokens: Optional[int],
    output_tokens: Optional[int],
) -> Optional[float]:
    """
    Compute estimated cost in USD.

    Returns None if both token counts are absent (no data to price).
    Returns 0.0 if tokens are explicitly zero.
    """
    if input_tokens is None and output_tokens is None:
        return None
    pricing = get_pricing(model_id)
    in_tok = input_tokens or 0
    out_tok = output_tokens or 0
    cost = (in_tok * pricing["input_per_1m"] + out_tok * pricing["output_per_1m"]) / 1_000_000
    return round(cost, 6)


def get_model_rates(model_id: Optional[str]) -> Tuple[float, float]:
    """Return (input_per_1m, output_per_1m) for a model."""
    pricing = get_pricing(model_id)
    return pricing["input_per_1m"], pricing["output_per_1m"]
