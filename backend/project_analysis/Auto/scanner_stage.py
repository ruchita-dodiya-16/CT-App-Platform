"""Scanner stage — runs security scanners in parallel via async subprocess.

Called from the meta orchestrator alongside the AI pipeline. Each scanner
writes its output to ``analysis/scanner_findings/<scanner>/``, then the
ingest normalizer merges everything into ``analysis/unified_findings.json``.

All 5 scanners run simultaneously using ``asyncio.gather()`` with
``return_exceptions=True`` so one failure cannot block the others.
"""

from __future__ import annotations

import asyncio
import json
import logging
import shutil
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from project_analysis.Auto.ingest import parse_findings, to_engine_finding
from project_analysis.Auto.ingest.models import UnifiedFinding

logger = logging.getLogger(__name__)

DEFAULT_SCANNER_TIMEOUT = 300  # 5 minutes per scanner


@dataclass
class ScannerResult:
    scanner: str
    output_path: Path | None = None
    findings_count: int = 0
    error: str = ""
    elapsed_seconds: float = 0.0


@dataclass
class ScannerStageResult:
    results: list[ScannerResult] = field(default_factory=list)
    unified_findings: list[UnifiedFinding] = field(default_factory=list)
    engine_findings: list[dict[str, Any]] = field(default_factory=list)


def _scanner_available(name: str) -> bool:
    """Check if a scanner binary is on PATH."""
    return shutil.which(name) is not None


async def _run_scanner_subprocess(
    cmd: list[str],
    *,
    scanner_name: str,
    output_path: Path,
    timeout: int,
    cwd: Path | None = None,
) -> ScannerResult:
    """Run a single scanner subprocess and return its result."""
    import time

    start = time.monotonic()
    output_path.parent.mkdir(parents=True, exist_ok=True)

    try:
        proc = await asyncio.create_subprocess_exec(
            *cmd,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            cwd=str(cwd) if cwd else None,
        )
        stdout, stderr = await asyncio.wait_for(proc.communicate(), timeout=timeout)
        elapsed = time.monotonic() - start

        # Some scanners exit non-zero when findings exist (e.g. grype, trivy)
        if proc.returncode not in (0, 1) and not output_path.is_file():
            error_msg = stderr.decode(errors="replace").strip()[:500]
            logger.warning("%s exited %d: %s", scanner_name, proc.returncode, error_msg)
            return ScannerResult(
                scanner=scanner_name,
                error=f"exit code {proc.returncode}: {error_msg}",
                elapsed_seconds=elapsed,
            )

        if not output_path.is_file():
            # Some scanners write to stdout instead of a file
            if stdout:
                output_path.write_bytes(stdout)

        if output_path.is_file() and output_path.stat().st_size > 0:
            logger.info(
                "%s completed in %.1fs, output: %s",
                scanner_name,
                elapsed,
                output_path,
            )
            return ScannerResult(
                scanner=scanner_name,
                output_path=output_path,
                elapsed_seconds=elapsed,
            )

        return ScannerResult(
            scanner=scanner_name,
            error="No output file produced",
            elapsed_seconds=elapsed,
        )

    except asyncio.TimeoutError:
        elapsed = time.monotonic() - start
        logger.warning("%s timed out after %ds", scanner_name, timeout)
        return ScannerResult(
            scanner=scanner_name,
            error=f"Timed out after {timeout}s",
            elapsed_seconds=elapsed,
        )
    except FileNotFoundError:
        return ScannerResult(
            scanner=scanner_name,
            error=f"{scanner_name} binary not found on PATH",
        )
    except Exception as exc:
        elapsed = time.monotonic() - start
        logger.exception("%s failed: %s", scanner_name, exc)
        return ScannerResult(
            scanner=scanner_name,
            error=str(exc),
            elapsed_seconds=elapsed,
        )


# ── Individual scanner runners ───────────────────────────────────────


async def run_semgrep(repo_path: Path, output_dir: Path, *, timeout: int = DEFAULT_SCANNER_TIMEOUT) -> ScannerResult:
    output = output_dir / "semgrep" / "results.sarif"
    if not _scanner_available("semgrep"):
        return ScannerResult(scanner="semgrep", error="semgrep not installed")
    return await _run_scanner_subprocess(
        ["semgrep", "scan", "--sarif", "--output", str(output), str(repo_path)],
        scanner_name="semgrep",
        output_path=output,
        timeout=timeout,
    )


async def run_codeql(repo_path: Path, output_dir: Path, *, timeout: int = DEFAULT_SCANNER_TIMEOUT) -> ScannerResult:
    output = output_dir / "codeql" / "results.sarif"
    if not _scanner_available("codeql"):
        return ScannerResult(scanner="codeql", error="codeql not installed")
    db_path = output_dir / "codeql" / "db"
    output.parent.mkdir(parents=True, exist_ok=True)
    # CodeQL requires a two-step process: create DB then analyze
    db_result = await _run_scanner_subprocess(
        [
            "codeql",
            "database",
            "create",
            str(db_path),
            "--language=python",
            "--source-root",
            str(repo_path),
            "--overwrite",
        ],
        scanner_name="codeql",
        output_path=db_path / "codeql-database.yml",
        timeout=timeout,
    )
    if db_result.error:
        return ScannerResult(scanner="codeql", error=f"DB creation failed: {db_result.error}")
    return await _run_scanner_subprocess(
        [
            "codeql",
            "database",
            "analyze",
            str(db_path),
            "--format=sarif-latest",
            f"--output={output}",
        ],
        scanner_name="codeql",
        output_path=output,
        timeout=timeout,
    )


async def run_trivy(repo_path: Path, output_dir: Path, *, timeout: int = DEFAULT_SCANNER_TIMEOUT) -> ScannerResult:
    output = output_dir / "trivy" / "results.sarif"
    if not _scanner_available("trivy"):
        return ScannerResult(scanner="trivy", error="trivy not installed")
    return await _run_scanner_subprocess(
        [
            "trivy",
            "fs",
            "--format",
            "sarif",
            "--output",
            str(output),
            str(repo_path),
        ],
        scanner_name="trivy",
        output_path=output,
        timeout=timeout,
    )


async def run_grype(repo_path: Path, output_dir: Path, *, timeout: int = DEFAULT_SCANNER_TIMEOUT) -> ScannerResult:
    output = output_dir / "grype" / "results.sarif"
    if not _scanner_available("grype"):
        return ScannerResult(scanner="grype", error="grype not installed")
    return await _run_scanner_subprocess(
        [
            "grype",
            f"dir:{repo_path}",
            "-o",
            "sarif",
            "--file",
            str(output),
        ],
        scanner_name="grype",
        output_path=output,
        timeout=timeout,
    )


async def run_osv_scanner(
    repo_path: Path, output_dir: Path, *, timeout: int = DEFAULT_SCANNER_TIMEOUT
) -> ScannerResult:
    output = output_dir / "osv" / "results.json"
    if not _scanner_available("osv-scanner"):
        return ScannerResult(scanner="osv", error="osv-scanner not installed")
    return await _run_scanner_subprocess(
        [
            "osv-scanner",
            "--json",
            "--output",
            str(output),
            str(repo_path),
        ],
        scanner_name="osv",
        output_path=output,
        timeout=timeout,
    )


# ── Main entry point ────────────────────────────────────────────────


async def run_all_scanners(
    repo_path: Path,
    output_dir: Path,
    *,
    repo: str = "",
    commit_sha: str = "",
    timeout: int = DEFAULT_SCANNER_TIMEOUT,
) -> ScannerStageResult:
    """Run all security scanners in parallel and normalise their output.

    Args:
        repo_path: Path to the cloned repository source code.
        output_dir: ``analysis/scanner_findings/`` directory.
        repo: Repository identifier (e.g. ``org/repo``) for stable IDs.
        commit_sha: Current commit SHA for stable IDs.
        timeout: Per-scanner timeout in seconds.

    Returns:
        A ``ScannerStageResult`` with per-scanner results, unified findings,
        and engine-compatible dicts ready for ``AutoFixEngine``.
    """
    logger.info(
        "Starting scanner stage: repo_path=%s, output_dir=%s, timeout=%ds",
        repo_path,
        output_dir,
        timeout,
    )

    scanner_tasks = [
        run_semgrep(repo_path, output_dir, timeout=timeout),
        run_codeql(repo_path, output_dir, timeout=timeout),
        run_trivy(repo_path, output_dir, timeout=timeout),
        run_grype(repo_path, output_dir, timeout=timeout),
        run_osv_scanner(repo_path, output_dir, timeout=timeout),
    ]

    raw_results = await asyncio.gather(*scanner_tasks, return_exceptions=True)

    results: list[ScannerResult] = []
    for r in raw_results:
        if isinstance(r, Exception):
            results.append(ScannerResult(scanner="unknown", error=str(r)))
        else:
            results.append(r)

    # Normalise all successful scanner outputs into unified findings
    all_findings: list[UnifiedFinding] = []
    for sr in results:
        if sr.output_path and sr.output_path.is_file():
            try:
                findings = parse_findings(
                    sr.output_path,
                    repo=repo,
                    commit_sha=commit_sha,
                )
                sr.findings_count = len(findings)
                all_findings.extend(findings)
                logger.info("Scanner %s produced %d findings", sr.scanner, len(findings))
            except Exception as exc:
                sr.error = f"Normalisation failed: {exc}"
                logger.warning("Failed to normalise %s output: %s", sr.scanner, exc)

    engine_findings = [to_engine_finding(f) for f in all_findings]

    total = sum(sr.findings_count for sr in results)
    errors = [sr.scanner for sr in results if sr.error]
    logger.info(
        "Scanner stage complete: %d total findings from %d scanners, %d errors (%s)",
        total,
        len(results),
        len(errors),
        ", ".join(errors) if errors else "none",
    )

    return ScannerStageResult(
        results=results,
        unified_findings=all_findings,
        engine_findings=engine_findings,
    )


def save_unified_findings(
    findings: list[UnifiedFinding],
    output_path: Path,
) -> Path:
    """Persist unified findings to disk as JSON."""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    data = [
        {
            "id": f.id,
            "source": f.source,
            "source_format": f.source_format,
            "title": f.title,
            "severity": f.severity,
            "normalized_severity": f.normalized_severity,
            "rule_id": f.rule_id,
            "cve_id": f.cve_id,
            "osv_id": f.osv_id,
            "ghsa_id": f.ghsa_id,
            "file_path": f.file_path,
            "start_line": f.start_line,
            "end_line": f.end_line,
            "package_name": f.package_name,
            "package_version": f.package_version,
            "ecosystem": f.ecosystem,
            "repo": f.repo,
            "commit_sha": f.commit_sha,
            "tags": list(f.tags),
        }
        for f in findings
    ]
    output_path.write_text(json.dumps(data, indent=2), encoding="utf-8")
    logger.info("Saved %d unified findings to %s", len(data), output_path)
    return output_path
