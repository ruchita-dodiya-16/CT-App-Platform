# Unified Finding Ingest (D1-T1)

Normalises scanner outputs from multiple security tools into a single
canonical `UnifiedFinding` model with **deterministic stable IDs**.

## Supported Formats

| Scanner       | Format        | Source label | Notes |
|---------------|---------------|--------------|-------|
| Semgrep       | SARIF v2.1    | `semgrep`    | SAST — preserves rule ID, location, fingerprints |
| CodeQL        | SARIF v2.1    | `codeql`     | SAST — preserves rule ID, severity scores |
| Trivy         | SARIF v2.1    | `trivy`      | SCA / container — CVE extracted from rule tags |
| Grype         | SARIF v2.1    | `grype`      | SCA — CVE extracted from rule ID and tags |
| OSV-Scanner   | OSV JSON      | `osv`        | SCA — preserves OSV/CVE/GHSA IDs, package info |
| Threat Model  | Internal JSON | `threat_model` | Existing `validated_deduplicated_threat_model.json` |

## Quick Start

```python
from pathlib import Path
from project_analysis.Auto.ingest import parse_findings, to_engine_finding

# Parse any supported file (format is auto-detected)
findings = parse_findings(Path("semgrep.sarif"), repo="myorg/api", commit_sha="abc123")

# Convert to dicts the existing AutoFixEngine expects
engine_dicts = [to_engine_finding(f) for f in findings]
```

### From an already-loaded dict

```python
from project_analysis.Auto.ingest import parse_findings_from_dict

findings = parse_findings_from_dict(sarif_data, source_hint="sarif", repo="org/repo")
```

## CLI Usage

```bash
python -m project_analysis.Auto.run_autofix \
  --threat-model analysis/validated_deduplicated_threat_model.json \
  --input semgrep.sarif \
  --input trivy.sarif.json \
  --input osv_results.json
```

The `--input-format` flag can force a specific parser (`sarif`, `osv`,
`threat_model`).  When omitted, the format is auto-detected from file
content.

## Adding a New Scanner Parser

1. Create `ingest/parsers/my_scanner_parser.py` with a class implementing
   the `FindingParser` protocol from `parsers/base.py`:
   - `can_parse(data: dict) -> bool`
   - `parse(data: dict, *, repo: str, commit_sha: str) -> list[UnifiedFinding]`
2. Register in `ingest/normalizer.py` → `_FORMAT_PARSERS` list.
3. Re-export from `ingest/parsers/__init__.py`.
4. Add golden fixture(s) under `ingest/tests/fixtures/`.
5. Add test class in `ingest/tests/`.

## Stable IDs

IDs are SHA-256 hashes of deterministic fields — no random UUIDs, no
timestamps.  The same input always produces the same ID.

**Code findings** are keyed by: `source + rule_id + file_path + start_line + repo + commit_sha`

**Dependency findings** are keyed by: `source + vuln_id + package_name + package_version + repo + commit_sha`

## Future Context Graph Join Keys

Every `UnifiedFinding` includes these fields for future graph integration:

| Field        | Purpose |
|--------------|---------|
| `repo`       | Links to Repository node |
| `commit_sha` | Links to specific Commit |
| `file_path`  | Links to File node |
| `id`         | Stable finding identity for dedup / tracking |
| `package_name` + `package_version` | Links to Dependency node |

## Disk Layout

```
analysis/
├── scanner_findings/        # Raw per-scanner outputs
│   ├── semgrep/
│   ├── codeql/
│   ├── trivy/
│   ├── grype/
│   └── osv/
└── unified_findings.json    # Canonical normalised output
```
