"""Spec §9.5 — StaticReachabilityHint.label literal must be exactly the v3 set."""

from __future__ import annotations

from typing import get_args, get_type_hints

from services.sca.models import StaticReachabilityHint


def test_static_reachability_label_literal_is_exactly_v3_set():
    hints = get_type_hints(StaticReachabilityHint)
    label_type = hints["label"]
    members = set(get_args(label_type))
    assert members == {
        "likely_used",
        "possibly_used",
        "no_static_evidence",
        "analysis_unavailable",
    }, f"static reachability label set drift detected: {members!r}"


def test_reserved_v25_semantic_label_is_not_in_static_reachability_domain():
    hints = get_type_hints(StaticReachabilityHint)
    members = set(get_args(hints["label"]))
    reserved = {"likely_reachable", "possibly_reachable", "uncertain"}
    overlap = members & reserved
    assert overlap == set(), f"static reachability must not reuse semantic v2.5 labels; got overlap {overlap!r}"
