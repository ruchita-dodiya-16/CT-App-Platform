"""
ai_runtime — Provider-agnostic LLM and agent runtime for CognitivTrust.

All LLM calls and agent orchestration go through this package.
No business logic imports provider SDKs (anthropic, openai, google.generativeai,
claude_agent_sdk) directly — those live only inside ai_runtime or the
LiteLLM proxy configuration.

Quick start::

    from ai_runtime import llm_router
    from ai_runtime.schemas import LLMCallMetadata

    response = await llm_router.chat(
        alias="agent_reasoner",
        messages=[{"role": "user", "content": "Analyze this code."}],
        metadata=LLMCallMetadata(
            feature_name="project_analysis",
            agent_key="architecture",
            pipeline_stage="architecture",
            purpose="Generate security architecture diagram",
        ),
    )
    print(response.content)
"""

from ai_runtime import llm_router
from ai_runtime.schemas import (
    AgentRequest,
    AgentResponse,
    AgentSpec,
    LLMCallMetadata,
    LLMChatResponse,
)

__all__ = [
    "llm_router",
    "AgentRequest",
    "AgentResponse",
    "AgentSpec",
    "LLMCallMetadata",
    "LLMChatResponse",
]
