# SCA v2.5 - Spec §7 Agent definitions (provider-agnostic AgentSpec)
from __future__ import annotations

from pathlib import Path

from ai_runtime.schemas import AgentSpec

_PROMPT_DIR = Path(__file__).with_name("prompts")


def _load_prompt(name: str) -> str:
    return (_PROMPT_DIR / name).read_text(encoding="utf-8")


_AGENT_PROMPT_FILES: dict[str, str] = {
    "explainer": "explainer_v1.md",
    "remediator": "remediator_v1.md",
    "pr_comment": "pr_comment_v1.md",
    "semantic_reachability": "semantic_reachability_v1.md",
    "copilot": "copilot_v1.md",
}


def sca_ai_trusted_system_instructions(agent_key: str, allowed_set_json: str) -> str:
    """Full system instructions with allowed set; omits the untrusted block (sent in the user turn, fenced)."""
    filename = _AGENT_PROMPT_FILES[agent_key]
    raw = _load_prompt(filename).replace("{{allowed_set_json}}", allowed_set_json)
    idx = raw.find("<UNTRUSTED_CONTENT>")
    if idx == -1:
        return raw.strip()
    return raw[:idx].rstrip()


def create_sca_intelligence_agents() -> dict[str, AgentSpec]:
    """Create AgentSpec definitions for all SCA intelligence agents."""
    return {
        "explainer": AgentSpec(
            name="explainer",
            prompt=_load_prompt("explainer_v1.md"),
            tools=[],
            model_alias="agent_fast",
        ),
        "remediator": AgentSpec(
            name="remediator",
            prompt=_load_prompt("remediator_v1.md"),
            tools=[],
            model_alias="agent_fast",
        ),
        "pr_comment": AgentSpec(
            name="pr_comment",
            prompt=_load_prompt("pr_comment_v1.md"),
            tools=[],
            model_alias="agent_fast",
        ),
        "semantic_reachability": AgentSpec(
            name="semantic_reachability",
            prompt=_load_prompt("semantic_reachability_v1.md"),
            tools=[],
            model_alias="agent_reasoner",
        ),
        "copilot": AgentSpec(
            name="copilot",
            prompt=_load_prompt("copilot_v1.md"),
            tools=[],
            model_alias="agent_fast",
        ),
    }
