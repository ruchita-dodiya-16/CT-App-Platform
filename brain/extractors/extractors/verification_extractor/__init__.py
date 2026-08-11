"""verification_extractor — addendum §1.4 #6.

Consumes `atoms.verification`, MERGEs to Neo4j (BatchWriter does that), and
re-emits the atom keyed for downstream linkers.
"""

from extractors.verification_extractor.extractor import VerificationExtractor

__all__ = ["VerificationExtractor"]
