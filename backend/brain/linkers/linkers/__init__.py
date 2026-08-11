"""Linker subsystem.

Linkers turn atoms into edges. They subscribe to `atoms.*` topics, query Neo4j
for endpoints, write `EdgeContract` records via MERGE, and (in the case of
`change_edge_linker`) maintain denormalized roll-ups on `ChangeAtom`.

Two execution modes:
  - Real-time: `aiokafka` consumer per linker (CALLS, IMPORTS, DEFINES,
    DETECTED_IN, ADDRESSES, change_edge, policy_match, intel_overlay).
  - Batch: Celery beat-driven (ownership, similarity, materialized_view_builder).
"""
