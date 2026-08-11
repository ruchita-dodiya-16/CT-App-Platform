#!/usr/bin/env python3
"""
diff_runs.py — Compare two Project Analysis runs against the §0 parity criteria.

Usage:
    python diff_runs.py <baseline_dir> <migrated_dir> [--json]

Examples:
    # Sanity check (self-comparison should be "identical"):
    python diff_runs.py baselines/my-repo/old_sdk baselines/my-repo/old_sdk

    # Real comparison:
    python diff_runs.py baselines/my-repo/old_sdk baselines/my-repo/migrated

Output: a human-readable parity report (or JSON with --json). Exit code 0 = parity
achieved; exit code 1 = one or more parity criteria failed.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any


# ---------------------------------------------------------------------------
# Parity thresholds (from §0 of the recovery plan)
# ---------------------------------------------------------------------------
FINDINGS_RECALL_MIN = 0.90          # ≥ 90% of SDK findings reproduced
CATEGORY_RECALL_MIN = 0.90          # ≥ 90% per specialist category
SEVERITY_DIST_TOLERANCE = 0.10      # ±10% per severity band
LLM_CALL_TOLERANCE = 0.10           # ±10% of SDK LLM call count
TOKEN_TOLERANCE = 0.15              # ±15% total tokens
COST_TOLERANCE = 0.10               # ±10% cost
LATENCY_TOLERANCE = 0.10            # ≤ SDK p95 + 10%


def _load_json(path: Path, name: str) -> dict[str, Any] | None:
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        return None
    except json.JSONDecodeError as e:
        print(f"  WARNING: {name} is not valid JSON: {e}", file=sys.stderr)
        return None


def _findings(model: dict[str, Any] | None) -> list[dict[str, Any]]:
    if model is None:
        return []
    return list(model.get("findings", model.get("verified_findings", [])))


def _severity_dist(findings: list[dict[str, Any]]) -> dict[str, int]:
    dist: dict[str, int] = {}
    for f in findings:
        sev = str(f.get("severity") or "unknown").lower()
        dist[sev] = dist.get(sev, 0) + 1
    return dist


def _category_dist(findings: list[dict[str, Any]]) -> dict[str, int]:
    dist: dict[str, int] = {}
    for f in findings:
        cat = str(f.get("category") or "unknown").lower()
        dist[cat] = dist.get(cat, 0) + 1
    return dist


def _fingerprint(finding: dict[str, Any]) -> str:
    """Minimal fingerprint: title + file_path + severity (case-insensitive)."""
    title = str(finding.get("title") or "").lower().strip()
    path = str(finding.get("file_path") or "").lower().strip()
    sev = str(finding.get("severity") or "").lower().strip()
    return f"{title}|{path}|{sev}"


def _check(name: str, value: float | bool, threshold: float | None = None,
           operator: str = ">=", unit: str = "") -> dict[str, Any]:
    if isinstance(value, bool):
        passed = value
        display = str(value)
        threshold_display = "true"
    elif threshold is None:
        passed = True
        display = f"{value}{unit}"
        threshold_display = "n/a"
    elif operator == ">=":
        passed = value >= threshold
        display = f"{value:.3f}{unit}"
        threshold_display = f">= {threshold}{unit}"
    elif operator == "<=":
        passed = value <= threshold
        display = f"{value:.3f}{unit}"
        threshold_display = f"<= {threshold}{unit}"
    elif operator == "within":
        passed = abs(value) <= threshold
        display = f"{value:+.1%}"
        threshold_display = f"within ±{threshold:.0%}"
    else:
        passed = True
        display = str(value)
        threshold_display = ""

    return {
        "name": name,
        "passed": passed,
        "value": display,
        "threshold": threshold_display,
    }


def compare_runs(baseline_dir: Path, migrated_dir: Path) -> dict[str, Any]:
    """Compare two run directories and return a structured parity report."""
    b_tm = _load_json(baseline_dir / "threat_model.json", "baseline/threat_model.json")
    m_tm = _load_json(migrated_dir / "threat_model.json", "migrated/threat_model.json")
    b_vt = _load_json(baseline_dir / "validated_deduplicated_threat_model.json", "baseline/validated")
    m_vt = _load_json(migrated_dir / "validated_deduplicated_threat_model.json", "migrated/validated")
    b_meta = _load_json(baseline_dir / "run_metadata.json", "baseline/run_metadata.json")
    m_meta = _load_json(migrated_dir / "run_metadata.json", "migrated/run_metadata.json")

    b_findings = _findings(b_vt or b_tm)
    m_findings = _findings(m_vt or m_tm)

    # --- Findings recall ---
    b_fps = {_fingerprint(f) for f in b_findings}
    m_fps = {_fingerprint(f) for f in m_findings}
    reproduced = len(b_fps & m_fps)
    recall = reproduced / len(b_fps) if b_fps else 1.0

    # --- Per-category recall ---
    b_by_cat = _category_dist(b_findings)
    m_by_cat = _category_dist(m_findings)
    cat_recalls: dict[str, float] = {}
    for cat, b_count in b_by_cat.items():
        m_count = m_by_cat.get(cat, 0)
        cat_recalls[cat] = min(m_count, b_count) / b_count if b_count else 1.0
    min_cat_recall = min(cat_recalls.values()) if cat_recalls else 1.0

    # --- Critical/High false negatives ---
    b_crithigh = {_fingerprint(f) for f in b_findings
                  if str(f.get("severity") or "").lower() in ("critical", "high")}
    m_crithigh = {_fingerprint(f) for f in m_findings
                  if str(f.get("severity") or "").lower() in ("critical", "high")}
    new_fn_crithigh = len(b_crithigh - m_crithigh)

    # --- Severity distribution delta ---
    b_sev = _severity_dist(b_findings)
    m_sev = _severity_dist(m_findings)
    all_sevs = set(b_sev) | set(m_sev)
    b_total = len(b_findings) or 1
    m_total = len(m_findings) or 1
    max_sev_delta = max(
        abs((b_sev.get(s, 0) / b_total) - (m_sev.get(s, 0) / m_total))
        for s in all_sevs
    ) if all_sevs else 0.0

    # --- Fallback writer check ---
    b_fallback_used = (b_vt or {}).get("metadata", {}).get("fallback_used", False)
    m_fallback_used = (m_vt or {}).get("metadata", {}).get("fallback_used", False)

    # --- Artifact set ---
    b_artifacts = {p.name for p in baseline_dir.iterdir() if p.is_file() and p.suffix != ".json" or p.name == "run_metadata.json"}
    m_artifacts = {p.name for p in migrated_dir.iterdir() if p.is_file() and p.suffix != ".json" or p.name == "run_metadata.json"}
    # Only compare canonical analysis artifacts
    _canonical = {"architecture.mmd", "threat_model.json", "validated_deduplicated_threat_model.json"}
    b_art_set = {p.name for p in baseline_dir.iterdir() if p.name in _canonical}
    m_art_set = {p.name for p in migrated_dir.iterdir() if p.name in _canonical}
    artifact_parity = b_art_set == m_art_set

    # --- Cost / token / latency (from run_metadata if metrics_collector populated) ---
    b_cost = (b_meta or {}).get("total_cost_usd")
    m_cost = (m_meta or {}).get("total_cost_usd")
    b_tokens = (b_meta or {}).get("total_tokens")
    m_tokens = (m_meta or {}).get("total_tokens")
    b_latency_ms = (b_meta or {}).get("total_latency_ms")
    m_latency_ms = (m_meta or {}).get("total_latency_ms")
    b_llm_calls = (b_meta or {}).get("total_llm_calls")
    m_llm_calls = (m_meta or {}).get("total_llm_calls")

    cost_delta = (m_cost - b_cost) / b_cost if (b_cost and m_cost) else None
    token_delta = (m_tokens - b_tokens) / b_tokens if (b_tokens and m_tokens) else None
    latency_delta = (m_latency_ms - b_latency_ms) / b_latency_ms if (b_latency_ms and m_latency_ms) else None
    call_delta = (m_llm_calls - b_llm_calls) / b_llm_calls if (b_llm_calls and m_llm_calls) else None

    checks = [
        _check("Findings recall vs SDK",     recall,          FINDINGS_RECALL_MIN,  ">="),
        _check("Min per-category recall",    min_cat_recall,  CATEGORY_RECALL_MIN,   ">="),
        _check("Crit/High false negatives",  new_fn_crithigh == 0, None),
        _check("Severity dist delta",         max_sev_delta,   SEVERITY_DIST_TOLERANCE, "<=", ""),
        _check("Artifact set matches",        artifact_parity),
        _check("Fallback not used (baseline)", not b_fallback_used),
        _check("Fallback not used (migrated)", not m_fallback_used),
    ]

    if cost_delta is not None:
        checks.append(_check("Cost delta",    cost_delta,  COST_TOLERANCE,    "within"))
    else:
        checks.append({"name": "Cost delta", "passed": None, "value": "N/A (no metadata)", "threshold": f"within ±{COST_TOLERANCE:.0%}"})

    if token_delta is not None:
        checks.append(_check("Token delta",   token_delta, TOKEN_TOLERANCE,   "within"))
    else:
        checks.append({"name": "Token delta", "passed": None, "value": "N/A (no metadata)", "threshold": f"within ±{TOKEN_TOLERANCE:.0%}"})

    if call_delta is not None:
        checks.append(_check("LLM call count delta", call_delta, LLM_CALL_TOLERANCE, "within"))
    else:
        checks.append({"name": "LLM call count delta", "passed": None, "value": "N/A (no metadata)", "threshold": f"within ±{LLM_CALL_TOLERANCE:.0%}"})

    if latency_delta is not None:
        checks.append(_check("Latency delta", latency_delta, LATENCY_TOLERANCE, "within"))
    else:
        checks.append({"name": "Latency delta", "passed": None, "value": "N/A (no metadata)", "threshold": f"within ±{LATENCY_TOLERANCE:.0%}"})

    passed_count = sum(1 for c in checks if c["passed"] is True)
    failed_count = sum(1 for c in checks if c["passed"] is False)
    unknown_count = sum(1 for c in checks if c["passed"] is None)
    parity_achieved = failed_count == 0 and unknown_count == 0

    return {
        "parity_achieved": parity_achieved,
        "summary": {
            "passed": passed_count,
            "failed": failed_count,
            "unknown": unknown_count,
        },
        "baseline_dir": str(baseline_dir),
        "migrated_dir": str(migrated_dir),
        "baseline_findings": len(b_findings),
        "migrated_findings": len(m_findings),
        "reproduced_findings": reproduced,
        "category_recalls": cat_recalls,
        "severity_distribution": {
            "baseline": b_sev,
            "migrated": m_sev,
        },
        "checks": checks,
    }


def print_report(report: dict[str, Any]) -> None:
    print("\n" + "=" * 72)
    print("  PARITY DIFF REPORT")
    print(f"  Baseline: {report['baseline_dir']}")
    print(f"  Migrated: {report['migrated_dir']}")
    print("=" * 72)
    print(f"\n  Findings:  baseline={report['baseline_findings']}  migrated={report['migrated_findings']}  reproduced={report['reproduced_findings']}")
    print()
    print(f"  {'Check':<40} {'Value':<20} {'Threshold':<25} {'Status'}")
    print(f"  {'-'*40} {'-'*20} {'-'*25} {'-'*6}")
    for c in report["checks"]:
        status = "PASS" if c["passed"] is True else ("FAIL" if c["passed"] is False else "???")
        print(f"  {c['name']:<40} {c['value']:<20} {c['threshold']:<25} {status}")

    print()
    s = report["summary"]
    print(f"  Totals: {s['passed']} passed / {s['failed']} failed / {s['unknown']} unknown")
    print()
    if report["parity_achieved"]:
        print("  ✓ PARITY ACHIEVED — all criteria met.")
    else:
        print("  ✗ PARITY NOT YET ACHIEVED — see failed checks above.")
    print("=" * 72 + "\n")

    if report.get("category_recalls"):
        print("  Per-category recall:")
        for cat, r in sorted(report["category_recalls"].items(), key=lambda x: x[1]):
            bar = "OK" if r >= 0.9 else "LOW"
            print(f"    {cat:<35} {r:.1%}  {bar}")
        print()


def main() -> int:
    parser = argparse.ArgumentParser(description="Compare two PA runs for parity.")
    parser.add_argument("baseline_dir", help="Path to baseline run directory (old_sdk/)")
    parser.add_argument("migrated_dir", help="Path to migrated run directory (migrated/)")
    parser.add_argument("--json", action="store_true", help="Output JSON instead of human-readable")
    args = parser.parse_args()

    baseline = Path(args.baseline_dir)
    migrated = Path(args.migrated_dir)

    if not baseline.is_dir():
        print(f"ERROR: baseline_dir not found: {baseline}", file=sys.stderr)
        return 2
    if not migrated.is_dir():
        print(f"ERROR: migrated_dir not found: {migrated}", file=sys.stderr)
        return 2

    report = compare_runs(baseline, migrated)

    if args.json:
        print(json.dumps(report, indent=2))
    else:
        print_report(report)

    return 0 if report["parity_achieved"] else 1


if __name__ == "__main__":
    sys.exit(main())
