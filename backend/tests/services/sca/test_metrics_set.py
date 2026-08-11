import pytest

from services.sca import _metrics


def test_metrics_set_includes_v3_observability_metrics():
    """TC-X-05"""
    assert set(_metrics.METRIC_NAMES) == {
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
