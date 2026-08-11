from __future__ import annotations

import os
from typing import Any

from core.exceptions import PlatformError


def _env_int(name: str, default: int) -> int:
    raw = os.getenv(name, str(default)).strip()
    try:
        return int(raw)
    except ValueError:
        return default


MCP_SECURITY_CONTEXT_TTL_HOURS = _env_int("MCP_SECURITY_CONTEXT_TTL_HOURS", 24)
MCP_SECURITY_DIFF_MAX_LINES_PER_HUNK = _env_int("MCP_SECURITY_DIFF_MAX_LINES_PER_HUNK", 400)
MCP_SECURITY_DIFF_MAX_HUNKS_PER_REVIEW = _env_int("MCP_SECURITY_DIFF_MAX_HUNKS_PER_REVIEW", 5)
MCP_SECURITY_DIFF_MAX_UTF8_BYTES = _env_int("MCP_SECURITY_DIFF_MAX_UTF8_BYTES", 5 * 1024 * 1024)
# Guard against a pathological single-line diff (e.g. a minified bundle on one
# line) that slips under the total-size cap but stalls the LLM/proxy and
# surfaces as an nginx 502. 200 KB/line is far above any human-authored line.
MCP_SECURITY_DIFF_MAX_LINE_BYTES = _env_int("MCP_SECURITY_DIFF_MAX_LINE_BYTES", 200 * 1024)
MCP_SECURITY_PERIL_BLOCK_THRESHOLD = _env_int("MCP_SECURITY_PERIL_BLOCK_THRESHOLD", 8)
MCP_SECURITY_PERIL_WARN_THRESHOLD = _env_int("MCP_SECURITY_PERIL_WARN_THRESHOLD", 7)

# secure_graph_review tool caps
MCP_SECURITY_GRAPH_MAX_FILES = _env_int("MCP_SECURITY_GRAPH_MAX_FILES", 64)
MCP_SECURITY_GRAPH_MAX_FILE_BYTES = _env_int(
    "MCP_SECURITY_GRAPH_MAX_FILE_BYTES",
    16_384,
)
MCP_SECURITY_GRAPH_MAX_TOTAL_BYTES = _env_int(
    "MCP_SECURITY_GRAPH_MAX_TOTAL_BYTES",
    512_000,
)
MCP_SECURITY_GRAPH_MAX_LLM_CALLS = _env_int(
    "MCP_SECURITY_GRAPH_MAX_LLM_CALLS",
    20,
)
MCP_SECURITY_GRAPH_SLICE_BUDGET_BYTES = _env_int(
    "MCP_SECURITY_GRAPH_SLICE_BUDGET_BYTES",
    12_000,
)


class MCPSecurityError(PlatformError):
    def __init__(
        self,
        message: str,
        *,
        error_code: str = "MCP_SECURITY_ERROR",
        status_code: int = 500,
        details: object | None = None,
    ) -> None:
        super().__init__(message, error_code=error_code, status_code=status_code, details=details)


class KnowledgeLoadError(MCPSecurityError):
    def __init__(self, message: str, *, details: object | None = None) -> None:
        super().__init__(
            message,
            error_code="MCP_SECURITY_KNOWLEDGE_LOAD_ERROR",
            status_code=500,
            details=details,
        )


class ContextNotFoundError(MCPSecurityError):
    def __init__(self, context_id: str) -> None:
        super().__init__(
            f"context_id not found or expired: {context_id}",
            error_code="MCP_SECURITY_CONTEXT_NOT_FOUND",
            status_code=404,
            details={"context_id": context_id},
        )


class CrossTenantAccessError(MCPSecurityError):
    def __init__(self, context_id: str) -> None:
        super().__init__(
            f"context_id not accessible to caller: {context_id}",
            error_code="MCP_SECURITY_CONTEXT_NOT_FOUND",
            status_code=404,
            details={"context_id": context_id},
        )


class LLMContractValidationError(MCPSecurityError):
    def __init__(self, agent_key: str, errors: list[dict[str, Any]]) -> None:
        super().__init__(
            f"LLM output failed contract validation for {agent_key}",
            error_code="MCP_SECURITY_LLM_CONTRACT_ERROR",
            status_code=502,
            details={"agent_key": agent_key, "errors": errors},
        )


class DiffTooLargeError(MCPSecurityError):
    def __init__(self, size_bytes: int, max_bytes: int) -> None:
        super().__init__(
            "Diff exceeds maximum allowed size",
            error_code="MCP_SECURITY_DIFF_TOO_LARGE",
            status_code=413,
            details={"size_bytes": size_bytes, "max_bytes": max_bytes},
        )


class GraphReviewInputTooLargeError(MCPSecurityError):
    def __init__(
        self,
        *,
        reason: str,
        limit: int,
        observed: int,
    ) -> None:
        super().__init__(
            f"secure_graph_review input exceeded limit: {reason}",
            error_code="MCP_SECURITY_GRAPH_INPUT_TOO_LARGE",
            status_code=413,
            details={"reason": reason, "limit": limit, "observed": observed},
        )
