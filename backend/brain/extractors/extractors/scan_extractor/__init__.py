"""scan_extractor — ThreatAtom / SecretLeakAtom / LicenseAtom / SbomAtom /
DataClassificationAtom / PolicyExceptionAtom.

Subscribes to ``raw.scan``. Future Snyk / Semgrep / GitGuardian / Trivy /
Syft / FOSSA plugins emit envelopes here.
"""

from extractors.scan_extractor.extractor import ScanExtractor

__all__ = ["ScanExtractor"]
