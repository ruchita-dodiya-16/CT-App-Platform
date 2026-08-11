"""code_extractor — Tree-sitter + Semgrep on the customer's repos.

In V1 we run via Project Analysis output most of the time (already-extracted
per-file info), and we have a streaming Tree-sitter pass for the top-5 langs:
py, js, ts, go, java.
"""

from extractors.code_extractor.extractor import CodeExtractor

__all__ = ["CodeExtractor"]
