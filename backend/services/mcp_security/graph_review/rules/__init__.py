"""Detection rule catalog for ``secure_graph_review``.

Public entry points:

- :data:`RULE_CATALOG` — ordered list of :class:`RuleSpec` (38 rules for v1).
- :func:`run_all_rules` — run every rule in the catalog against a graph + repo.

Each rule is a small, cheap function: it takes the fully-linked merged
:class:`CodeGraph` and the :class:`VirtualRepo` (so body-text heuristics can
be applied where the graph alone is insufficient) and returns a list of
:class:`GraphFinding`.
"""

from services.mcp_security.graph_review.rules._catalog import (  # noqa: F401
    RULE_CATALOG,
    RuleSpec,
    run_all_rules,
)

__all__ = ["RULE_CATALOG", "RuleSpec", "run_all_rules"]
