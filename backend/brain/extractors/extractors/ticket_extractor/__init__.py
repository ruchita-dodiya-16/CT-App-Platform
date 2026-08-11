"""ticket_extractor — TicketAtom / EpicAtom / SprintAtom / OkrAtom / RoadmapItemAtom.

Subscribes to ``raw.ticket``. Future Jira / Linear / Asana / GitHub-issues
plugins emit envelopes here; this extractor canonicalises them into typed
atoms that fill the ``work`` slice of :class:`BrainContextBundle`.
"""

from extractors.ticket_extractor.extractor import TicketExtractor

__all__ = ["TicketExtractor"]
