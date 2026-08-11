"""Finding-shape normalisation helpers used by the API read path.

Extracted into a standalone module (no FastAPI / SQLAlchemy imports) so that
unit tests can import these functions directly without pulling in the full app
import chain.
"""

from __future__ import annotations


def normalize_threat_model_for_response(threat_model_json: dict | None) -> dict | None:
    """Normalise every finding in the returned threat model into the canonical UI shape.

    Baselines persisted before or after the agent migration may contain findings in the
    flat verified shape (severity_label, file_path/line, remediation) rather than the
    canonical UI shape (severity, locations[], fix). This function runs on the API read
    path so the frontend always receives a consistent shape regardless of which worker
    image or schema version produced the stored baseline.

    Normalisation rules (all additive — existing correct fields are never overwritten):
      • severity_label / severity_raw  → severity
      • file_path + line               → locations[{file, lines}]   (when locations absent)
      • remediation / recommended_fix / recommendation → fix         (when fix absent)
      • description                    → threat_description          (when threat_description absent)

    Works on a shallow copy of the top-level dict; finding dicts are shallow-copied only
    when a field needs to be added so we never mutate the original DB value in memory.
    """
    if not isinstance(threat_model_json, dict):
        return threat_model_json
    result = dict(threat_model_json)
    findings = result.get("findings")
    if not isinstance(findings, list):
        return result
    normalised = []
    for finding in findings:
        if not isinstance(finding, dict):
            normalised.append(finding)
            continue

        needs_copy = (
            (not finding.get("severity") and (finding.get("severity_label") or finding.get("severity_raw")))
            or (not finding.get("locations") and finding.get("file_path"))
            or (
                not finding.get("fix")
                and (finding.get("remediation") or finding.get("recommended_fix") or finding.get("recommendation"))
            )
            or (not finding.get("threat_description") and finding.get("description"))
        )
        if needs_copy:
            finding = dict(finding)

        if not finding.get("severity"):
            label = finding.get("severity_label") or finding.get("severity_raw")
            if label:
                finding["severity"] = label

        if not finding.get("locations") and finding.get("file_path"):
            line = finding.get("line")
            lines_str = f"{line}-{line}" if line is not None else None
            loc: dict = {"file": finding["file_path"]}
            if lines_str:
                loc["lines"] = lines_str
            finding["locations"] = [loc]

        if not finding.get("fix"):
            fix_val = finding.get("remediation") or finding.get("recommended_fix") or finding.get("recommendation")
            if fix_val:
                finding["fix"] = fix_val

        if not finding.get("threat_description") and finding.get("description"):
            finding["threat_description"] = finding["description"]

        normalised.append(finding)
    result["findings"] = normalised
    return result
