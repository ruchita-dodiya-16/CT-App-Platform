"""Ingest TestAtom + TEST_COVERS edges into Brain Neo4j.

Walks the configured repo roots, finds Python test files (``test_*.py``,
``*_test.py``), and for each ``def test_…`` function:

* parses the file with the stdlib ``ast`` module
* records the test function's name, file path, line range
* extracts the *symbols* imported into the file (``from x import a, b``
  and ``import a``) and the *call targets* inside the test body
* the intersection — symbols that are imported AND actually invoked in
  the body — is the set of "functions this test exercises"

It then writes one ``TestAtom`` per test function and one
``TEST_COVERS`` edge per intersected symbol that matches a known
``FunctionAtom`` in Brain by suffix on the atom id.

Why direct-to-Neo4j and not the regular ingest pipeline?

This is a one-shot demo seeder for the local dev stack. The production
pipeline goes via the ingest service + Redpanda; doing it via Cypher
here keeps the dependency graph small (just ``neo4j`` driver) and
finishes in seconds against the local DB so we can run the end-to-end
demo without standing up another producer.

Usage::

    python3 scripts/ingest_test_atoms.py \\
        --org-id 1 \\
        --repo-root /Users/jimiljoshi/work \\
        --neo4j-uri bolt://localhost:7687 \\
        --neo4j-pass "$NEO4J_PASS"

The script is idempotent — re-running merges (``MERGE``) instead of
creating duplicates.
"""

from __future__ import annotations

import argparse
import ast
import logging
import os
import re
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable

try:
    from neo4j import GraphDatabase
except ImportError:  # pragma: no cover
    print(
        "neo4j driver not installed. Run: pip install 'neo4j>=5.0'",
        file=sys.stderr,
    )
    raise

_LOG = logging.getLogger("ingest_test_atoms")

_TEST_FILE_RE = re.compile(r"(^test_.*\.py$|.*_test\.py$)")
_IGNORED_DIRS = {
    "__pycache__",
    ".git",
    "node_modules",
    ".venv",
    "venv",
    ".tox",
    ".pytest_cache",
    "build",
    "dist",
}


@dataclass
class _TestRecord:
    """One ``def test_…`` function, normalised."""

    repo: str
    repo_root: Path
    file_rel: str
    test_name: str
    line_start: int
    line_end: int
    covers: list[str] = field(default_factory=list)

    @property
    def atom_id(self) -> str:
        # Mirrors the existing FunctionAtom id-shape: stable and
        # human-readable so it round-trips through logs.
        slug_path = self.file_rel.replace("/", "_").replace(".", "_")
        repo_slug = self.repo.replace("/", "_").replace("-", "_")
        return f"test_1_{repo_slug}_{slug_path}_{self.test_name}_{self.line_start}"


def _imports_and_calls(tree: ast.AST) -> tuple[set[str], dict[str, set[str]]]:
    """Return (file-level imported symbols, per-test-function call set)."""
    imported: set[str] = set()
    calls_by_func: dict[str, set[str]] = {}

    for node in ast.iter_child_nodes(tree):
        if isinstance(node, ast.ImportFrom):
            for alias in node.names:
                imported.add(alias.asname or alias.name)
        elif isinstance(node, ast.Import):
            for alias in node.names:
                imported.add((alias.asname or alias.name).split(".")[0])

    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef) and node.name.startswith("test_"):
            calls: set[str] = set()
            for child in ast.walk(node):
                if not isinstance(child, ast.Call):
                    continue
                if isinstance(child.func, ast.Name):
                    calls.add(child.func.id)
                elif isinstance(child.func, ast.Attribute):
                    calls.add(child.func.attr)
            calls_by_func[node.name] = calls
    return imported, calls_by_func


def _extract_tests_from_file(repo: str, repo_root: Path, file: Path) -> list[_TestRecord]:
    try:
        source = file.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return []

    try:
        tree = ast.parse(source)
    except SyntaxError:
        _LOG.debug("syntax error parsing %s", file)
        return []

    imported, calls_by_func = _imports_and_calls(tree)
    out: list[_TestRecord] = []

    for node in ast.iter_child_nodes(tree):
        if isinstance(node, ast.FunctionDef) and node.name.startswith("test_"):
            calls = calls_by_func.get(node.name, set())
            covers = sorted(calls.intersection(imported))
            line_end = max(
                (getattr(child, "lineno", node.lineno) for child in ast.walk(node)),
                default=node.lineno,
            )
            out.append(
                _TestRecord(
                    repo=repo,
                    repo_root=repo_root,
                    file_rel=str(file.relative_to(repo_root)),
                    test_name=node.name,
                    line_start=node.lineno,
                    line_end=line_end,
                    covers=covers,
                )
            )
    return out


def _walk_tests(repo_root: Path, repo: str) -> Iterable[_TestRecord]:
    """Yield every test record under a single repo root."""
    if not repo_root.exists():
        _LOG.warning("repo root missing: %s", repo_root)
        return
    for root, dirs, files in os.walk(repo_root):
        dirs[:] = [d for d in dirs if d not in _IGNORED_DIRS and not d.startswith(".")]
        for fname in files:
            if not _TEST_FILE_RE.match(fname):
                continue
            yield from _extract_tests_from_file(repo, repo_root, Path(root) / fname)


_MERGE_TEST_ATOM = """
MERGE (t:Atom {id: $atom_id})
ON CREATE SET t.created_at = datetime()
SET t.type           = 'test',
    t:TestAtom,
    t.org_id         = $org_id,
    t.repo           = $repo,
    t.summary        = $summary,
    t.test_name      = $test_name,
    t.test_file      = $test_file,
    t.line_start     = $line_start,
    t.line_end       = $line_end,
    t.covers_json    = $covers_json,
    t.source_system  = 'static_analysis',
    t.confidence     = 0.85,
    t.event_time     = datetime(),
    t.ingest_time    = datetime(),
    t.schema_version = 1,
    t.atom_id        = $atom_id
RETURN t.id AS id
"""

_LINK_TEST_TO_FUNCTION = """
MATCH (t:Atom {id: $test_id})
MATCH (f:Atom)
WHERE f.type = 'function'
  AND f.org_id IN [0, $org_id]
  // FunctionAtom IDs end in ``_{func_name}_{line_number}`` — match on
  // exactly that suffix to avoid spurious substring hits.
  AND f.id =~ $pattern
  // Skip atoms that live under a test directory; those are themselves
  // ``def test_…`` functions and shouldn't be linked as production
  // coverage targets even if their name happens to collide.
  AND NOT f.id CONTAINS '_tests_'
  AND ($repo = '' OR f.id CONTAINS $repo_slug)
WITH t, f
LIMIT 5
MERGE (t)-[r:TEST_COVERS]->(f)
ON CREATE SET r.created_at = datetime()
RETURN count(r) AS linked
"""


class _Ingestor:
    def __init__(self, *, uri: str, user: str, password: str, org_id: int) -> None:
        self._driver = GraphDatabase.driver(uri, auth=(user, password))
        self._org_id = org_id

    def close(self) -> None:
        self._driver.close()

    def ingest(self, records: list[_TestRecord]) -> dict[str, int]:
        atoms_created = 0
        edges_linked = 0
        with self._driver.session() as session:
            for rec in records:
                summary = (
                    f"{rec.test_name} in {rec.file_rel}"
                    + (f" — covers: {', '.join(rec.covers)}" if rec.covers else "")
                )
                session.run(
                    _MERGE_TEST_ATOM,
                    atom_id=rec.atom_id,
                    org_id=self._org_id,
                    repo=rec.repo,
                    summary=summary[:512],
                    test_name=rec.test_name,
                    test_file=rec.file_rel,
                    line_start=rec.line_start,
                    line_end=rec.line_end,
                    covers_json=str(rec.covers),
                )
                atoms_created += 1
                # Repos are stored on FunctionAtom IDs in the
                # un-normalised form (e.g. ``brain-auth-service``).
                # Match on that form rather than the underscored
                # variant we use elsewhere.
                repo_slug = rec.repo.split("/", 1)[-1] if "/" in rec.repo else rec.repo
                for func_name in rec.covers:
                    pattern = f".*_{re.escape(func_name)}_\\d+$"
                    rows = session.run(
                        _LINK_TEST_TO_FUNCTION,
                        test_id=rec.atom_id,
                        pattern=pattern,
                        repo=rec.repo,
                        repo_slug=repo_slug,
                        org_id=self._org_id,
                    ).single()
                    if rows:
                        edges_linked += int(rows.get("linked") or 0)
        return {"atoms_created": atoms_created, "edges_linked": edges_linked}


def _parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    p.add_argument("--org-id", type=int, default=1)
    p.add_argument(
        "--repo-root",
        action="append",
        required=True,
        help=(
            "One or more directories holding repo clones — each immediate "
            "subdirectory is treated as a separate repo. Repeat to merge "
            "multiple roots."
        ),
    )
    p.add_argument(
        "--repo-prefix",
        default="jimil-ct/",
        help=(
            "Prefix prepended to each subdirectory name to form the repo "
            "identifier (must match the value used by other Brain ingestors)."
        ),
    )
    p.add_argument("--neo4j-uri", default="bolt://localhost:7687")
    p.add_argument("--neo4j-user", default="neo4j")
    p.add_argument(
        "--neo4j-pass",
        default=os.environ.get("NEO4J_PASSWORD")
        or os.environ.get("NEO4J_PASS")
        or "",
        help="Neo4j password. Defaults to $NEO4J_PASSWORD / $NEO4J_PASS.",
    )
    p.add_argument("-v", "--verbose", action="store_true")
    return p.parse_args()


def main() -> int:
    args = _parse_args()
    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(asctime)s %(levelname)-7s %(message)s",
    )

    if not args.neo4j_pass:
        print("error: --neo4j-pass not provided and NEO4J_PASSWORD unset", file=sys.stderr)
        return 2

    started = time.perf_counter()
    all_records: list[_TestRecord] = []
    for root_str in args.repo_root:
        root = Path(root_str).expanduser().resolve()
        if not root.exists():
            _LOG.warning("skipping missing root: %s", root)
            continue
        for entry in sorted(root.iterdir()):
            if not entry.is_dir() or entry.name.startswith("."):
                continue
            repo = f"{args.repo_prefix}{entry.name}"
            records = list(_walk_tests(entry, repo))
            if records:
                _LOG.info("%-32s  %d test(s)", repo, len(records))
                all_records.extend(records)

    if not all_records:
        _LOG.warning("no test files found under %s", args.repo_root)
        return 1

    ingestor = _Ingestor(
        uri=args.neo4j_uri,
        user=args.neo4j_user,
        password=args.neo4j_pass,
        org_id=args.org_id,
    )
    try:
        stats = ingestor.ingest(all_records)
    finally:
        ingestor.close()

    elapsed = time.perf_counter() - started
    _LOG.info(
        "done — %d atoms / %d edges in %.2fs",
        stats["atoms_created"],
        stats["edges_linked"],
        elapsed,
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
