"""outcome_linker — back-links merge/incident/close outcomes to ProvenanceAtoms.

Subscribes to:
  atoms.merge     (MergeAtom events → outcome="merged")
  atoms.incident  (IncidentAtom events → outcome="incident")
  atoms.change    (ChangeAtom close events → outcome="superseded")
"""

from extractors.outcome_linker.linker import OutcomeLinker

__all__ = ["OutcomeLinker"]
