"""
AgentSpec map for Metrics Intelligence.

``sdk_runner.run_metrics_intelligence_agent`` loads this map and uses
``ai_runtime.AgentSpec`` (provider-neutral) instead of ``claude_agent_sdk.AgentDefinition``.
"""

from __future__ import annotations

import os

from ai_runtime.schemas import AgentSpec
from metrics_intelligence.agent_helpers.feature_tag_enricher import (
    feature_tag_enricher_description,
    feature_tag_enricher_prompt,
)
from metrics_intelligence.agent_helpers.prompt_intent_classifier import (
    prompt_intent_classifier_description,
    prompt_intent_classifier_prompt,
)
from metrics_intelligence.agent_helpers.session_work_classifier import (
    session_work_classifier_description,
    session_work_classifier_prompt,
)

_DEFAULT_TOOLS: list[str] = []


def _model_alias_for_agent(agent_key: str, default_alias: str) -> str:
    """``METRICS_INTELLIGENCE_MODEL_<KEY>`` overrides the default alias."""
    env_key = f"METRICS_INTELLIGENCE_MODEL_{agent_key.upper()}"
    v = os.getenv(env_key, "").strip()
    return v or default_alias


def create_metrics_intelligence_agents() -> dict[str, AgentSpec]:
    """AgentSpec definitions with per-agent model-alias defaults + env overrides."""
    return {
        "prompt_intent_classifier": AgentSpec(
            name="prompt_intent_classifier",
            description=prompt_intent_classifier_description,
            prompt=prompt_intent_classifier_prompt,
            tools=_DEFAULT_TOOLS,
            model_alias=_model_alias_for_agent("prompt_intent_classifier", "agent_fast"),
        ),
        "session_work_classifier": AgentSpec(
            name="session_work_classifier",
            description=session_work_classifier_description,
            prompt=session_work_classifier_prompt,
            tools=_DEFAULT_TOOLS,
            model_alias=_model_alias_for_agent("session_work_classifier", "agent_fast"),
        ),
        "feature_tag_enricher": AgentSpec(
            name="feature_tag_enricher",
            description=feature_tag_enricher_description,
            prompt=feature_tag_enricher_prompt,
            tools=_DEFAULT_TOOLS,
            model_alias=_model_alias_for_agent("feature_tag_enricher", "agent_fast"),
        ),
    }
