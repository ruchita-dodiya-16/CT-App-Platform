"""
Phase 2 — Pre-generation guidance + Post-generation validation.

Composes Phase 1 agent runners and Phase 1B rules engine accessor into
two clean orchestrated flows for IDE hook integration:

* **Pre-generation:** hook payload → intent extraction → rule matching → guidance
* **Post-generation:** hook payload with diff → diff normalization → rule validation

Usage::

    from phase2.orchestrators.pre_generation import run_pre_generation
    from phase2.orchestrators.post_generation import run_post_generation
"""
