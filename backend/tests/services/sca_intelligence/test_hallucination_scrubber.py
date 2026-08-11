from ai_engine.sca_intelligence.hallucination_scrubber import scrub


def test_hallucination_scrubber():
    """
    SPEC §16 row 13.4
    (a) Allowed CVE/GHSA/pkg@ver pass through unchanged.
    (b) Unknown tokens -> [unverified], redaction_applied=True.
    (c) Above threshold -> drop=True.
    """
    allowed_advs = {"CVE-2020-1234", "GHSA-abcd-efgh-ijkl"}
    allowed_pkgs = {"lodash", "npm:react"}

    # (a) Allowed pass through
    text_a = "This fixes CVE-2020-1234 in lodash@4.17.21 and GHSA-abcd-efgh-ijkl in react@18.0.0."
    res_a = scrub(text_a, allowed_advisory_ids=allowed_advs, allowed_package_names=allowed_pkgs)
    assert res_a.text == text_a
    assert not res_a.redaction_applied
    assert not res_a.drop

    # (b) Unknown tokens -> [unverified]
    text_b = "This fixes CVE-2020-1234 in lodash@4.17.21 and CVE-2021-9999 in unknown-pkg@1.0.0."
    res_b = scrub(text_b, allowed_advisory_ids=allowed_advs, allowed_package_names=allowed_pkgs)
    assert "CVE-2020-1234" in res_b.text
    assert "lodash@4.17.21" in res_b.text
    assert "[unverified]" in res_b.text
    assert "CVE-2021-9999" not in res_b.text
    assert "unknown-pkg" not in res_b.text
    assert res_b.redaction_applied
    # 4 tokens total: CVE-2020-1234, lodash@4.17.21, CVE-2021-9999, unknown-pkg@1.0.0
    # 2 unverified. 2/4 = 0.5 > 0.30 threshold
    assert res_b.drop

    # (c) Below threshold -> drop=False
    # 4 allowed, 1 unverified -> 1/5 = 0.2 < 0.30
    text_c = "CVE-2020-1234 lodash@1.0.0 lodash@2.0.0 lodash@3.0.0 CVE-9999-9999"
    res_c = scrub(text_c, allowed_advisory_ids=allowed_advs, allowed_package_names=allowed_pkgs)
    assert res_c.redaction_applied
    assert not res_c.drop
