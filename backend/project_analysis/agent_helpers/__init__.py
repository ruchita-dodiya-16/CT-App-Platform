"""
Project Analysis agent behavioral contracts.

Each module defines for one or more agents:
- description: short role and stage (used by create_agents).
- prompt: production system prompt (used by create_agents).
- *_OUTPUT_SCHEMA / *_REASONING / *_TOOL_GUIDANCE / *_SEPARATION: full contract.

See CONTRACTS.md for pipeline stages, schema versions, and shared rules.
"""

from project_analysis.agent_helpers.architecture import (
    architecture_description,
    architecture_prompt,
)
from project_analysis.agent_helpers.meta_orchestrator import (
    meta_orchestrator_description,
    meta_orchestrator_prompt,
)
from project_analysis.agent_helpers.runtime_configuration import (
    runtime_configuration_description,
    runtime_configuration_prompt,
)
from project_analysis.agent_helpers.threat_modeler import (
    ai_surface_description,
    ai_surface_prompt,
    authorization_invariant_description,
    authorization_invariant_prompt,
    runtime_exposure_description,
    runtime_exposure_prompt,
    state_machine_description,
    state_machine_prompt,
    threat_modeler_description,
    threat_modeler_prompt,
    untrusted_input_flow_description,
    untrusted_input_flow_prompt,
)
from project_analysis.agent_helpers.verification_engine import (
    verification_engine_description,
    verification_engine_prompt,
)

# Backward-compat aliases for any code that still uses the old names.
input_sink_reachability_description = untrusted_input_flow_description
input_sink_reachability_prompt = untrusted_input_flow_prompt
trust_and_authorization_description = authorization_invariant_description
trust_and_authorization_prompt = authorization_invariant_prompt

__all__ = [
    "meta_orchestrator_description",
    "meta_orchestrator_prompt",
    "architecture_description",
    "architecture_prompt",
    "threat_modeler_description",
    "threat_modeler_prompt",
    # Current names
    "untrusted_input_flow_description",
    "untrusted_input_flow_prompt",
    "authorization_invariant_description",
    "authorization_invariant_prompt",
    # Legacy aliases (kept for backward compatibility)
    "input_sink_reachability_description",
    "input_sink_reachability_prompt",
    "trust_and_authorization_description",
    "trust_and_authorization_prompt",
    "ai_surface_description",
    "ai_surface_prompt",
    "runtime_exposure_description",
    "runtime_exposure_prompt",
    "state_machine_description",
    "state_machine_prompt",
    "runtime_configuration_description",
    "runtime_configuration_prompt",
    "verification_engine_description",
    "verification_engine_prompt",
]
