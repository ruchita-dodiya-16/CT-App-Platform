from datetime import UTC, datetime

import pytest
from brain_api.services.project_prs import (
    BlastRadiusInputs,
    ChangeSnapshotRow,
    ImpactInputs,
    ProjectPRSReceipt,
    compute_blast_radius_factor,
    compute_impact_weight,
    compute_project_prs,
)


def test_compute_blast_radius_factor_clamps():
    assert compute_blast_radius_factor(BlastRadiusInputs(files_changed=0, loc_changed=0)) == 1.0
    assert compute_blast_radius_factor(BlastRadiusInputs(files_changed=2000, loc_changed=20000)) == 2.5
    # inside
    assert compute_blast_radius_factor(BlastRadiusInputs(files_changed=10, loc_changed=100)) == 1.2


@pytest.mark.parametrize(
    ("tier", "blocked", "files", "loc", "expected"),
    [
        ("tier_0", False, 0, 0, 5.0),
        ("tier_1", False, 0, 0, 3.0),
        ("tier_2", False, 0, 0, 2.0),
        ("tier_3", False, 0, 0, 1.0),
        ("unknown", False, 0, 0, 1.0),
        ("tier_0", True, 0, 0, 5.0 * 1.5),
        ("tier_1", True, 2000, 20000, 3.0 * 2.5 * 1.5),
        ("unknown", False, 10, 100, 1.0 * 1.2),
    ],
)
def test_compute_impact_weight(tier, blocked, files, loc, expected):
    inputs = ImpactInputs(
        service_criticality=tier,
        is_policy_blocked=blocked,
        files_changed=files,
        loc_changed=loc,
    )
    assert compute_impact_weight(inputs) == pytest.approx(expected, 0.001)


def create_receipt() -> ProjectPRSReceipt:
    return ProjectPRSReceipt(
        project_id="proj_1",
        org_id=1,
        window_start=datetime.now(UTC),
        window_end=datetime.now(UTC),
        n_changes=0,
        weights_version="prs_v2",
        weighting_basis="service_criticality+blast_radius+policy_block",
        evidence_completeness_mean=0.0,
    )


def test_compute_project_prs_empty():
    with pytest.raises(ValueError, match="rows must not be empty"):
        compute_project_prs(rows=[], receipt_meta=create_receipt())


def test_compute_project_prs_all_closed():
    row1 = ChangeSnapshotRow(
        change_id="c1",
        score=90,
        score_unit=0.9,
        band="ready",
        confidence=0.8,
        impact_weight=1.0,
        evidence_completeness=1.0,
        change_status="merged",
        is_policy_blocked=False,
    )
    res = compute_project_prs(rows=[row1], receipt_meta=create_receipt())
    assert res.project_score == 90.0
    assert res.open_pr_exposure == 0.0
    assert res.receipt.n_changes == 1
    assert res.receipt.evidence_completeness_mean == 1.0


def test_compute_project_prs_mixed():
    row1 = ChangeSnapshotRow(
        change_id="c1",
        score=100,
        score_unit=1.0,
        band="ready",
        confidence=0.9,
        impact_weight=3.0,
        evidence_completeness=1.0,
        change_status="merged",
        is_policy_blocked=False,
    )
    row2 = ChangeSnapshotRow(
        change_id="c2",
        score=50,
        score_unit=0.5,
        band="warn",
        confidence=0.8,
        impact_weight=1.0,
        evidence_completeness=0.5,
        change_status="open",
        is_policy_blocked=False,
    )
    res = compute_project_prs(rows=[row1, row2], receipt_meta=create_receipt())
    # weighted mean: (100 * 3 + 50 * 1) / 4 = 350 / 4 = 87.5
    assert res.project_score == 87.5
    # open PR exposure: only row2, weighted mean is 50 * 1 / 1 = 50.0
    assert res.open_pr_exposure == 50.0
    assert res.receipt.n_changes == 2
    assert res.receipt.evidence_completeness_mean == 0.75
