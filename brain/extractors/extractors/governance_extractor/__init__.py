"""governance_extractor — consumes governance verdicts and policy definitions.

Source path: existing `backend/services/governance/policy_engine.py`
fork-emits each verdict to `raw.governance`. We transform into a
`GovernanceTraceAtom` stamped with `change_id` if present.

Policy create/update events (kind=policy_create, policy_update) are
mapped to `PolicyAtom` nodes so the Brain's pr_review strategy can
include org governance policies in context responses.
"""

from extractors.governance_extractor.extractor import GovernanceExtractor

__all__ = ["GovernanceExtractor"]
