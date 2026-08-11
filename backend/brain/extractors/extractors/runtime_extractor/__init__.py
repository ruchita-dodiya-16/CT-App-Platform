"""runtime_extractor — IncidentAtom / RuntimeErrorAtom / AlertAtom /
PerformanceAtom / SloBudgetAtom / OnCallAtom.

Subscribes to ``raw.runtime``. Future Sentry / PagerDuty / Datadog /
OpsGenie plugins emit envelopes here; this extractor canonicalises them
into the typed atoms that fill the ``operating`` slice of
:class:`BrainContextBundle`.
"""

from extractors.runtime_extractor.extractor import RuntimeExtractor

__all__ = ["RuntimeExtractor"]
