"""Graph-based secure review primitives for ``secure_graph_review``.

Public surface is re-exported from :mod:`services.mcp_security.graph_review_service`;
this package owns the indexer, the deterministic detector, the subgraph slicer
and the LLM verifier prompt. All pieces are model-agnostic: the LLM layer is
reached only through ``policy_intelligence.agent_json.run_json_agent``.
"""
