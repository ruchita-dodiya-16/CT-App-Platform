"""infra_extractor — ServiceAtom / DataStoreAtom / TrustBoundaryAtom /
CapacityAtom / FeatureFlagAtom.

Subscribes to ``raw.infra``. Future Terraform / Pulumi / Crossplane /
k8s-controller plugins emit envelopes here.
"""

from extractors.infra_extractor.extractor import InfraExtractor

__all__ = ["InfraExtractor"]
