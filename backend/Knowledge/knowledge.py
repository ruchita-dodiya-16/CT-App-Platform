"""
Distilled knowledge packets for LLM agent prompts.

Each constant below is the exact text of one packet under
`Knowledge/distillations/`. Files are read once at import time and exposed as
module-level strings, so a prompt is assembled with plain concatenation:

    from Knowledge.knowledge import (
        UNIVERSAL_GROUNDING_RULES,
        MANIFEST_GUIDANCE,
        JOURNEYS_GUIDANCE,
    )

    prompt = base + UNIVERSAL_GROUNDING_RULES + MANIFEST_GUIDANCE + ...

Raw `Knowledge/*.md` source files are human documentation only. They are
never injected into any prompt; only the distilled `distillations/*.md`
files are.
"""

import os

_DISTILLATIONS_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "distillations")


def _read(filename: str) -> str:
    with open(os.path.join(_DISTILLATIONS_DIR, filename), "r", encoding="utf-8") as f:
        return f.read().strip()


UNIVERSAL_GROUNDING_RULES = _read("universal_grounding_rules.md")
MANIFEST_GUIDANCE = _read("d2_step1_system.md")
JOURNEYS_GUIDANCE = _read("d2_step3_journeys.md")

# Shared packets used by multiple sub-agents
CRITICAL_ASSETS = _read("d2_step2_assets.md")
TRUST_BOUNDARIES = _read("d2_step4_boundaries.md")
ATTACKER_MINDSET = _read("attacker_mindset.md")

# AuthorizationInvariant packets
IDOR_TAXONOMY = _read("idor_taxonomy.md")
IDOR_PAIRS = _read("idor_pairs.md")

# IntegrityBoundary packets
MICROSERVICES_AUTH = _read("microservices_auth.md")
CONFUSED_DEPUTY = _read("confused_deputy.md")
INPUT_TAMPERING = _read("input_tampering.md")
MTLS_PATTERNS = _read("mtls_patterns.md")

# RuntimeExposure packets
SERVICE_MESH = _read("service_mesh.md")

# StateMachine packets
BUSINESS_LOGIC_PATTERNS = _read("business_logic_patterns.md")
BUSINESS_LOGIC_PAIRS = _read("business_logic_pairs.md")

# DangerousCapability packets
SSRF_SUBSECTION = _read("ssrf_subsection.md")

# Verification Engine packets
TRIAGE_CLASSIFICATION = _read("triage_classification.md")
FP_VALIDATION_PROCESS = _read("fp_validation_process.md")
EXPLOITABILITY_ASSESSMENT = _read("exploitability_assessment.md")
ATTRIBUTE_SCORING = _read("attribute_scoring.md")
FRAMEWORK_PATTERNS = _read("framework_patterns.md")

# RuntimeExposure + infrastructure packets
CONTAINER_SECURITY = _read("container_security.md")
