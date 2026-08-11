from __future__ import annotations

import logging
from typing import Mapping

_logger = logging.getLogger(__name__)

METRIC_NAMES = {
    "sca_verify_dependencies_requests_total",
    "sca_verify_dependencies_verdicts_total",
    "sca_verify_dependencies_latency_ms_avg",
    "sca_verify_dependencies_top_blocked_packages",
    "sca_verify_dependencies_error_rate",
    "sca_transitive_parse_total",
    "sca_transitive_parse_latency_ms",
    "sca_transitive_graph_nodes",
    "sca_transitive_graph_edges",
    "sca_transitive_graph_truncated_total",
    "sca_exploitability_lookup_total",
    "sca_exploitability_lookup_latency_ms",
    "sca_exploitability_source_failure_total",
    "sca_exploitability_levels_total",
    "sca_reachability_analysis_total",
    "sca_reachability_analysis_latency_ms",
    "sca_reachability_files_scanned",
    "sca_reachability_truncated_total",
    "sca_reachability_labels_total",
}


def emit_metric(name: str, value: float = 1.0, labels: Mapping[str, str] | None = None) -> None:
    if name not in METRIC_NAMES:
        return
    _logger.debug("sca.metric name=%s value=%s labels=%s", name, value, dict(labels or {}))
