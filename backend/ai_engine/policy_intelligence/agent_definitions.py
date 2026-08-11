"""
AgentSpec map for Policy + Intelligence.

``sdk_runner.run_policy_intelligence_agent`` loads this map and uses
``AgentSpec.prompt`` as the system prompt and ``AgentSpec.model_alias`` for
model routing via the ai_runtime llm_router.
"""

from __future__ import annotations

import os

from ai_runtime.schemas import AgentSpec

from policy_intelligence.agent_helpers.guidance_agent import (
    guidance_agent_description,
    guidance_agent_prompt,
)
from policy_intelligence.agent_helpers.intent_analyzer import (
    intent_analyzer_description,
    intent_analyzer_prompt,
)
from policy_intelligence.agent_helpers.policy_distiller import (
    policy_distiller_description,
    policy_distiller_prompt,
)
from policy_intelligence.agent_helpers.project_policy import (
    project_policy_description,
    project_policy_prompt,
)
from policy_intelligence.agent_helpers.secure_diff_candidate_generator import (
    secure_diff_candidate_generator_description,
    secure_diff_candidate_generator_prompt,
)
from policy_intelligence.agent_helpers.secure_graph_verifier import (
    secure_graph_verifier_description,
    secure_graph_verifier_prompt,
)
from policy_intelligence.agent_helpers.secure_intent_classifier import (
    secure_intent_classifier_description,
    secure_intent_classifier_prompt,
)
from policy_intelligence.agent_helpers.secure_plan_critic import (
    secure_plan_critic_description,
    secure_plan_critic_prompt,
)
from policy_intelligence.agent_helpers.validation_agent import (
    validation_agent_description,
    validation_agent_prompt,
)

_DEFAULT_TOOLS: list[str] = []

# Model aliases — point to llm profile aliases (agent_reasoner = Sonnet, agent_fast = Haiku)
_ALIAS_REASONER = "agent_reasoner"
_ALIAS_FAST = "agent_fast"


def _alias_for_agent(agent_key: str, default: str) -> str:
    """``POLICY_INTELLIGENCE_MODEL_<KEY>`` env var maps to model alias override."""
    env_key = f"POLICY_INTELLIGENCE_MODEL_{agent_key.upper()}"
    v = os.getenv(env_key, "").strip()
    # If override is a raw model name, pass it through; otherwise use as alias
    return v or default


def create_policy_intelligence_agents() -> dict[str, AgentSpec]:
    """Create AgentSpec definitions for all policy intelligence agents."""
    return {
        "policy_distiller": AgentSpec(
            name="policy_distiller",
            description=policy_distiller_description,
            prompt=policy_distiller_prompt,
            tools=_DEFAULT_TOOLS,
            model_alias=_alias_for_agent("policy_distiller", _ALIAS_REASONER),
        ),
        "project_policy": AgentSpec(
            name="project_policy",
            description=project_policy_description,
            prompt=project_policy_prompt,
            tools=_DEFAULT_TOOLS,
            model_alias=_alias_for_agent("project_policy", _ALIAS_REASONER),
        ),
        "intent_analyzer": AgentSpec(
            name="intent_analyzer",
            description=intent_analyzer_description,
            prompt=intent_analyzer_prompt,
            tools=_DEFAULT_TOOLS,
            model_alias=_alias_for_agent("intent_analyzer", _ALIAS_REASONER),
        ),
        "guidance_agent": AgentSpec(
            name="guidance_agent",
            description=guidance_agent_description,
            prompt=guidance_agent_prompt,
            tools=_DEFAULT_TOOLS,
            model_alias=_alias_for_agent("guidance_agent", _ALIAS_REASONER),
        ),
        "validation_agent": AgentSpec(
            name="validation_agent",
            description=validation_agent_description,
            prompt=validation_agent_prompt,
            tools=_DEFAULT_TOOLS,
            model_alias=_alias_for_agent("validation_agent", _ALIAS_FAST),
        ),
        "secure_intent_classifier": AgentSpec(
            name="secure_intent_classifier",
            description=secure_intent_classifier_description,
            prompt=secure_intent_classifier_prompt,
            tools=_DEFAULT_TOOLS,
            model_alias=_alias_for_agent("secure_intent_classifier", _ALIAS_FAST),
        ),
        "secure_plan_critic": AgentSpec(
            name="secure_plan_critic",
            description=secure_plan_critic_description,
            prompt=secure_plan_critic_prompt,
            tools=_DEFAULT_TOOLS,
            model_alias=_alias_for_agent("secure_plan_critic", _ALIAS_FAST),
        ),
        "secure_diff_candidate_generator": AgentSpec(
            name="secure_diff_candidate_generator",
            description=secure_diff_candidate_generator_description,
            prompt=secure_diff_candidate_generator_prompt,
            tools=_DEFAULT_TOOLS,
            model_alias=_alias_for_agent("secure_diff_candidate_generator", _ALIAS_FAST),
        ),
        "secure_graph_verifier": AgentSpec(
            name="secure_graph_verifier",
            description=secure_graph_verifier_description,
            prompt=secure_graph_verifier_prompt,
            tools=_DEFAULT_TOOLS,
            model_alias=_alias_for_agent("secure_graph_verifier", _ALIAS_FAST),
        ),
    }
