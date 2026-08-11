r"""Golden corpus loader for the AutoFix eval harness.

Responsibilities
----------------
- Discover eval cases by scanning ``fixtures/findings/*.json``.
- Build ``EvalCase`` instances from embedded ``_eval_meta`` blocks.
- Copy corpus fixture files to a temporary directory before each run so
  the engine can mutate them without touching committed fixtures.
- Patch the ``<PLACEHOLDER>`` token in finding ``locations[0]["file"]``
  with the actual runtime path.
- Load the expected-metrics baseline from ``fixtures/baselines/``.

Rules
-----
- Never mutate committed fixtures directly.
- Produce readable errors when fixture files are missing.
- Support both Windows (``\``) and POSIX (``/``) path separators.
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import Any

from .contracts import EvalCase

# Root of the eval package (tests/eval/).
_EVAL_ROOT = Path(__file__).resolve().parent.parent

# Canonical fixture paths.
FIXTURES_ROOT = _EVAL_ROOT / "fixtures"
FINDINGS_DIR = FIXTURES_ROOT / "findings"
CORPUS_DIR = FIXTURES_ROOT / "corpus"
BASELINES_DIR = FIXTURES_ROOT / "baselines"


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


def load_eval_cases(root: Path | None = None) -> list[EvalCase]:
    """Discover and return all eval cases from ``fixtures/findings/*.json``.

    Each finding JSON must contain a top-level ``_eval_meta`` object that
    drives ``EvalCase`` construction.  Cases are returned in deterministic
    alphabetical order by ``case_id``.

    Parameters
    ----------
    root:
        Override the default ``fixtures/findings`` directory (useful in
        tests that want a subset).  When ``None``, uses ``FINDINGS_DIR``.
    """
    findings_dir = root or FINDINGS_DIR
    if not findings_dir.is_dir():
        raise FileNotFoundError(
            f"eval findings directory not found: {findings_dir}\nRun the eval setup or check the fixture path."
        )

    cases: list[EvalCase] = []
    for path in sorted(findings_dir.glob("*.json")):
        try:
            case = _case_from_finding_path(path)
        except (KeyError, ValueError) as exc:
            raise ValueError(f"Failed to load eval case from {path}: {exc}") from exc
        cases.append(case)

    if not cases:
        raise ValueError(
            f"No eval cases found in {findings_dir}. Ensure fixtures/findings/ contains at least one *.json file."
        )
    return cases


def copy_case_repo_to_tmp(case: EvalCase, tmp_path: Path) -> Path:
    """Copy the corpus fixture directory for *case* into *tmp_path*.

    Returns the path of the copy inside *tmp_path*.  The original fixture
    files are never modified.

    Parameters
    ----------
    case:
        The eval case whose fixture directory will be copied.
    tmp_path:
        Target base directory (typically pytest's ``tmp_path`` fixture).
    """
    if not case.repo_fixture_path.is_dir():
        raise FileNotFoundError(
            f"Corpus fixture directory not found for case '{case.case_id}': {case.repo_fixture_path}"
        )
    dest = tmp_path / case.case_id
    if dest.exists():
        shutil.rmtree(dest)
    shutil.copytree(case.repo_fixture_path, dest)
    return dest


def load_finding(case: EvalCase, source_file_path: Path) -> dict[str, Any]:
    """Load the finding fixture and patch the placeholder file path.

    The token ``<PLACEHOLDER>`` inside ``locations[0]["file"]`` is replaced
    with the actual *source_file_path* so the engine can resolve the file.

    Parameters
    ----------
    case:
        The eval case providing the finding fixture path.
    source_file_path:
        Absolute path to the (copied) source file in the temp directory.
    """
    if not case.finding_fixture_path.is_file():
        raise FileNotFoundError(f"Finding fixture not found for case '{case.case_id}': {case.finding_fixture_path}")
    raw = case.finding_fixture_path.read_text(encoding="utf-8")
    finding: dict[str, Any] = json.loads(raw)

    # Strip harness-only metadata key before passing to the engine.
    finding.pop("_eval_meta", None)

    # Patch placeholder with the actual temp-dir path.
    # Use forward slashes on all platforms for consistency with the engine's
    # _resolve_source_path which checks is_absolute() and is_file().
    locations = finding.get("locations") or []
    if locations:
        locations[0]["file"] = source_file_path.as_posix()

    return finding


def load_expected_baseline(path: Path | None = None) -> dict[str, Any]:
    """Load the expected metrics baseline JSON.

    Parameters
    ----------
    path:
        Explicit path to the baseline JSON.  Defaults to
        ``fixtures/baselines/expected_metrics.json``.
    """
    target = path or (BASELINES_DIR / "expected_metrics.json")
    if not target.is_file():
        raise FileNotFoundError(
            f"Expected baseline metrics file not found: {target}\n"
            "Run the eval suite once with --update-baseline to generate it."
        )
    return json.loads(target.read_text(encoding="utf-8"))


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------


def _case_from_finding_path(path: Path) -> EvalCase:
    """Build an ``EvalCase`` from a finding JSON fixture.

    The JSON must have a ``_eval_meta`` object with at least:
    ``case_id``, ``name``, ``category``, ``language``,
    ``corpus_subdir``, ``input_filename``.
    """
    raw = path.read_text(encoding="utf-8")
    data: dict[str, Any] = json.loads(raw)

    meta: dict[str, Any] = data.get("_eval_meta")  # type: ignore[assignment]
    if not meta:
        raise KeyError(f"Finding fixture '{path}' is missing the '_eval_meta' block.")

    case_id: str = meta["case_id"]
    corpus_subdir: str = meta["corpus_subdir"]
    input_filename: str = meta.get("input_filename", "input.js")

    repo_fixture_path = CORPUS_DIR / corpus_subdir
    if not repo_fixture_path.is_dir():
        raise FileNotFoundError(f"Corpus directory for case '{case_id}' not found: {repo_fixture_path}")

    expected_reason_contains_raw = meta.get("expected_reason_contains") or []
    expected_reason_contains: tuple[str, ...] = tuple(expected_reason_contains_raw)

    return EvalCase(
        case_id=case_id,
        name=meta.get("name", case_id),
        category=meta["category"],
        language=meta["language"],
        repo_fixture_path=repo_fixture_path,
        finding_fixture_path=path,
        expected_tier=meta.get("expected_tier"),
        expected_patch=bool(meta.get("expected_patch", True)),
        expected_validator_pass=meta.get("expected_validator_pass"),
        expected_reason_contains=expected_reason_contains,
        expected_files_touched_max=int(meta.get("expected_files_touched_max", 1)),
        expected_changed_lines_max=meta.get("expected_changed_lines_max"),
        allow_llm=bool(meta.get("allow_llm", False)),
        evidence_profile=meta.get("evidence_profile", "stub"),
        metadata={
            "input_filename": input_filename,
            "source": "fixture",
        },
    )
