"""customer_extractor — CustomerAtom / CustomerImpactAtom / CommitmentAtom /
BusinessMetricAtom.

Subscribes to ``raw.customer``. Future Salesforce / HubSpot / Zendesk /
internal CRM plugins emit envelopes here.
"""

from extractors.customer_extractor.extractor import CustomerExtractor

__all__ = ["CustomerExtractor"]
