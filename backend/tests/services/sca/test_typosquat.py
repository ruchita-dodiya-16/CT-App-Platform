from services.sca.typosquat import TyposquatDetector


def test_detect_typosquat(popular_packages_fixture):
    detector = TyposquatDetector(popular_packages=popular_packages_fixture)
    # exact match -> not a typosquat
    assert detector.detect(ecosystem="pypi", name="requests") is None
    # close match -> typosquat
    match = detector.detect(ecosystem="pypi", name="reqeusts")
    assert match is not None
    assert match.target_name == "requests"
    assert match.reason_code == "possible_typosquat"
