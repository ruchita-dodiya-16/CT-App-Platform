"""docs_extractor — DocumentAtom / RfcAtom / AdrAtom / PatternAtom /
AntipatternAtom / LibraryRecommendationAtom.

Subscribes to ``raw.docs``. Future Confluence / Notion / Google Docs /
repo-markdown crawlers emit envelopes here.
"""

from extractors.docs_extractor.extractor import DocsExtractor

__all__ = ["DocsExtractor"]
