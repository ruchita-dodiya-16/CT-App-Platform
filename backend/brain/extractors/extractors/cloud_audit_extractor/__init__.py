"""cloud_audit_extractor — AccessGrantAtom / JitAccessAtom / PermissionRequestAtom.

Subscribes to ``raw.cloud_audit``. Future CloudTrail / GCP audit / Azure
activity-log / Okta system-log plugins emit envelopes here.
"""

from extractors.cloud_audit_extractor.extractor import CloudAuditExtractor

__all__ = ["CloudAuditExtractor"]
