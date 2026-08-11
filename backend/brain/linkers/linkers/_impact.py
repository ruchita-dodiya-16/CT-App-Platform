from __future__ import annotations


def compute_blast_radius_factor(*, files_changed: int, loc_changed: int) -> float:
    return min(2.5, max(1.0, 1.0 + (0.01 * files_changed) + (0.001 * loc_changed)))


def compute_impact_weight(
    *,
    service_criticality: str,
    files_changed: int,
    loc_changed: int,
    is_policy_blocked: bool,
) -> float:
    tier_weight = {
        "tier_0": 5.0,
        "tier_1": 3.0,
        "tier_2": 2.0,
        "tier_3": 1.0,
        "unknown": 1.0,
    }.get(service_criticality, 1.0)
    weight = tier_weight * compute_blast_radius_factor(
        files_changed=files_changed,
        loc_changed=loc_changed,
    )
    if is_policy_blocked:
        weight *= 1.5
    return weight
