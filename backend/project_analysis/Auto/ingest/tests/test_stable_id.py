"""Tests for deterministic stable ID generation."""

from project_analysis.Auto.ingest.stable_id import generate_stable_id


class TestStableId:
    def test_same_inputs_same_output(self):
        a = generate_stable_id(source="semgrep", rule_id="r1", file_path="a.py", line_start=10)
        b = generate_stable_id(source="semgrep", rule_id="r1", file_path="a.py", line_start=10)
        assert a == b

    def test_different_source_different_id(self):
        a = generate_stable_id(source="semgrep", rule_id="r1", file_path="a.py", line_start=10)
        b = generate_stable_id(source="codeql", rule_id="r1", file_path="a.py", line_start=10)
        assert a != b

    def test_different_line_different_id(self):
        a = generate_stable_id(source="s", rule_id="r", file_path="f", line_start=10)
        b = generate_stable_id(source="s", rule_id="r", file_path="f", line_start=11)
        assert a != b

    def test_sha256_length(self):
        sid = generate_stable_id(source="s", rule_id="r")
        assert len(sid) == 64

    def test_dependency_finding_keyed_by_package(self):
        a = generate_stable_id(source="osv", cve_id="CVE-1", package_name="foo", package_version="1.0")
        b = generate_stable_id(source="osv", cve_id="CVE-1", package_name="foo", package_version="2.0")
        assert a != b

    def test_no_random_component(self):
        results = set()
        for _ in range(100):
            results.add(generate_stable_id(source="s", rule_id="r"))
        assert len(results) == 1
