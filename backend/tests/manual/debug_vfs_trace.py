#!/usr/bin/env python3
"""
VFS Pipeline Debug Trace
========================
Instruments the VFS stack and runs a simulated analysis to produce a
structured call trace. Useful for diagnosing credential, caching, or
tool-dispatch issues without adding permanent log changes.

Usage:
  # Run simulated trace (no real API calls):
  python backend/tests/manual/debug_vfs_trace.py

  # Run against real VCS (requires credentials in env):
  ANTHROPIC_API_KEY=... GITHUB_TOKEN=... \\
  python backend/tests/manual/debug_vfs_trace.py --real

  # Output as JSON for machine parsing:
  python backend/tests/manual/debug_vfs_trace.py --json

  # Show only read_file events:
  python backend/tests/manual/debug_vfs_trace.py --filter read_file
"""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import functools
import inspect
import json
import os
import sys
import time
import uuid
from typing import Any, Callable, Dict, List, Optional

# ---------------------------------------------------------------------------
# Script-level globals (mutated after CLI parse)
# ---------------------------------------------------------------------------

_events: List[Dict[str, Any]] = []
_stats: Dict[str, int] = {
    "api_calls_tree": 0,
    "api_calls_file": 0,
    "cache_hits": 0,
    "cache_misses": 0,
    "sessions_created": 0,
    "sessions_cleaned": 0,
}
_script_start: float = time.monotonic()
_filter_label: Optional[str] = None
_json_mode: bool = False

# Tracks whether the most-recent _get_cached_file lookup was a hit.
# NOTE: Only reliable for sequential read_file calls; concurrent batch
# reads may reflect the last concurrent completion rather than each
# individual read. Sufficient for diagnostic purposes.
_last_file_cache_hit: Optional[bool] = None

# ---------------------------------------------------------------------------
# Token sanitiser
# ---------------------------------------------------------------------------

_SENSITIVE_KEYS = frozenset({"token", "access_token", "installation_token", "api_key", "secret", "password"})


def _sanitise_token(value: Any) -> str:
    """Replace a credential value with tok:***{last4}."""
    if isinstance(value, str):
        if len(value) >= 4:
            return f"tok:***{value[-4:]}"
        return "tok:***"
    return repr(value)


def _sanitise_value(key: str, value: Any) -> Any:
    """Sanitise a single arg value based on key name and type."""
    lkey = key.lower()
    if any(s in lkey for s in _SENSITIVE_KEYS):
        return _sanitise_token(value)
    # Format RepoSession objects concisely
    if hasattr(value, "full_name") and hasattr(value, "ref"):
        return f"{value.full_name}@{value.ref[:8]}"
    # Format VFSAnalysisContext objects
    if hasattr(value, "analysis_id") and hasattr(value, "sessions"):
        return f"VFSAnalysisContext(analysis_id={value.analysis_id})"
    # Truncate long strings
    if isinstance(value, str) and len(value) > 80:
        return value[:77] + "..."
    # Summarise long lists
    if isinstance(value, list) and len(value) > 8:
        return f"[{len(value)} items]"
    return value


def _sanitise_args(d: Dict[str, Any]) -> Dict[str, Any]:
    return {k: _sanitise_value(k, v) for k, v in d.items()}


# ---------------------------------------------------------------------------
# Event formatting and recording
# ---------------------------------------------------------------------------


def _ts_str(ts: float) -> str:
    """Format elapsed seconds since script start as MM:SS.mmm."""
    e = ts - _script_start
    m = int(e // 60)
    s = e % 60
    return f"{m:02d}:{s:06.3f}"


def _print_event(ev: Dict[str, Any]) -> None:
    lines = [f"\n[TRACE] {_ts_str(ev['timestamp'])}  {ev['label']}"]
    for k, v in ev.get("args", {}).items():
        lines.append(f"        {k}={v}")
    if ev.get("error"):
        lines.append(f"        → ERROR: {ev['error']}")
    else:
        for k, v in ev.get("result", {}).items():
            lines.append(f"        → {k}={v}")
        lines.append(f"        → duration={ev['duration_s']:.3f}s")
    print("\n".join(lines))


def _record(ev: Dict[str, Any]) -> None:
    _events.append(ev)
    if _filter_label is None or _filter_label in ev["label"]:
        if not _json_mode:
            _print_event(ev)


# ---------------------------------------------------------------------------
# Trace decorator factory
# ---------------------------------------------------------------------------


def trace(label: str, result_extractor: Optional[Callable] = None) -> Callable:
    """Return a decorator that wraps async/sync callables with VFS trace instrumentation.

    Args:
        label:            Trace label shown in output (e.g. ``VCSContentService.read_file``).
        result_extractor: Optional ``fn(result, sanitised_args) -> dict`` that extracts
                          key/value pairs to include in the trace "→" lines.
    """

    def decorator(fn: Callable) -> Callable:
        is_coro = inspect.iscoroutinefunction(fn)
        try:
            sig = inspect.signature(fn)
        except (ValueError, TypeError):
            sig = None

        def _build_args(args: tuple, kwargs: dict) -> Dict[str, Any]:
            if sig is None:
                return {}
            try:
                bound = sig.bind(*args, **kwargs)
                bound.apply_defaults()
                return _sanitise_args({k: v for k, v in bound.arguments.items() if k != "self"})
            except TypeError:
                return {}

        @functools.wraps(fn)
        async def async_wrapper(*args: Any, **kwargs: Any) -> Any:
            ad = _build_args(args, kwargs)
            t0 = time.monotonic()
            err: Optional[str] = None
            res: Any = None
            try:
                res = await fn(*args, **kwargs)
                return res
            except Exception as exc:
                err = str(exc)
                raise
            finally:
                dur = time.monotonic() - t0
                rr: Dict[str, Any] = {}
                if err is None and result_extractor is not None:
                    try:
                        rr = result_extractor(res, ad) or {}
                    except Exception:
                        pass
                _record(
                    {
                        "label": label,
                        "timestamp": t0,
                        "args": ad,
                        "result": rr,
                        "duration_s": round(dur, 4),
                        "error": err,
                    }
                )

        @functools.wraps(fn)
        def sync_wrapper(*args: Any, **kwargs: Any) -> Any:
            ad = _build_args(args, kwargs)
            t0 = time.monotonic()
            err: Optional[str] = None
            res: Any = None
            try:
                res = fn(*args, **kwargs)
                return res
            except Exception as exc:
                err = str(exc)
                raise
            finally:
                dur = time.monotonic() - t0
                rr: Dict[str, Any] = {}
                if err is None and result_extractor is not None:
                    try:
                        rr = result_extractor(res, ad) or {}
                    except Exception:
                        pass
                _record(
                    {
                        "label": label,
                        "timestamp": t0,
                        "args": ad,
                        "result": rr,
                        "duration_s": round(dur, 4),
                        "error": err,
                    }
                )

        return async_wrapper if is_coro else sync_wrapper

    return decorator


# ---------------------------------------------------------------------------
# Mock objects for simulated mode
# ---------------------------------------------------------------------------

FAKE_TOKEN = "ghp_SimulatedInstallationToken9abc"
FAKE_INSTALLATION_ID = "99887766"

_FAKE_TREE = [
    {"type": "blob", "path": "src/auth.py", "size": 2048},
    {"type": "blob", "path": "src/main.py", "size": 1024},
    {"type": "blob", "path": "src/models.py", "size": 3072},
    {"type": "blob", "path": "src/utils.py", "size": 512},
    {"type": "blob", "path": "src/config.py", "size": 768},
    {"type": "blob", "path": "tests/test_auth.py", "size": 1536},
    {"type": "blob", "path": "tests/test_main.py", "size": 1280},
    {"type": "blob", "path": "README.md", "size": 4096},
    {"type": "blob", "path": "requirements.txt", "size": 256},
    {"type": "blob", "path": "Dockerfile", "size": 512},
    {"type": "tree", "path": "src"},
    {"type": "tree", "path": "tests"},
]

_FAKE_CONTENT: Dict[str, str] = {
    "src/auth.py": (
        '"""Authentication module."""\n\ndef verify_token(token: str) -> bool:\n    return len(token) > 0\n'
    ),
    "src/main.py": ('"""Main application entry point."""\n\nfrom .auth import verify_token\n\ndef main():\n    pass\n'),
    "src/models.py": (
        '"""Data models."""\nfrom dataclasses import dataclass\n\n@dataclass\nclass User:\n    id: int\n    name: str\n'
    ),
    "src/utils.py": ('"""Utility functions."""\n\ndef sanitize(s: str) -> str:\n    return s.strip()\n'),
    "src/config.py": ('"""Configuration."""\nDEBUG = False\nDATABASE_URL = "postgresql://localhost/app"\n'),
    "tests/test_auth.py": (
        '"""Auth tests."""\nfrom src.auth import verify_token\n\ndef test_verify():\n    assert verify_token(\'abc\')\n'
    ),
    "tests/test_main.py": ('"""Main tests."""\nfrom src.main import main\n\ndef test_main():\n    main()\n'),
    "README.md": "# Payments Service\n\nZero-clone VFS trace simulation.\n",
    "requirements.txt": "fastapi>=0.100\nsqlalchemy>=2.0\nhttpx>=0.25\n",
    "Dockerfile": (
        'FROM python:3.11-slim\nCOPY . /app\nRUN pip install -r requirements.txt\nCMD ["python", "-m", "src.main"]\n'
    ),
}


class _MockPlugin:
    """Simulated VCS plugin that returns fake tree and file content."""

    async def get_repository_tree(self, token: str, owner: str, repo: str, ref: str = "HEAD") -> List[Dict[str, Any]]:
        _stats["api_calls_tree"] += 1
        await asyncio.sleep(0.05)  # simulate network latency
        return _FAKE_TREE

    async def get_file_content(self, token: str, owner: str, repo: str, path: str, ref: str = "HEAD") -> Dict[str, str]:
        _stats["api_calls_file"] += 1
        await asyncio.sleep(0.02)  # simulate network latency
        content = _FAKE_CONTENT.get(path, f"# {path}\n# Simulated content\n")
        return {"content": content}


class _MockRateLimiter:
    """No-op rate limiter for simulation."""

    @contextlib.asynccontextmanager
    async def acquire(self, provider: str, org_id: int):  # type: ignore[override]
        yield

    def update_from_headers(self, provider: str, org_id: int, headers: Dict[str, str]) -> None:
        pass


class _MockRedis:
    """In-memory Redis substitute that tracks cache hits and misses.

    Provides the ``get`` / ``setex`` interface used by VCSContentService.
    The first access to any key is a miss; subsequent accesses are hits.
    """

    def __init__(self) -> None:
        self._store: Dict[str, str] = {}

    def get(self, key: str) -> Optional[str]:
        global _last_file_cache_hit
        value = self._store.get(key)
        hit = value is not None
        _last_file_cache_hit = hit
        if hit:
            _stats["cache_hits"] += 1
        else:
            _stats["cache_misses"] += 1
        return value

    def setex(self, key: str, ttl: int, value: str) -> None:
        self._store[key] = value


# ---------------------------------------------------------------------------
# Result extractors
# ---------------------------------------------------------------------------


def _extract_init_session(session: Any, _args: Dict[str, Any]) -> Dict[str, Any]:
    if session is None:
        return {}
    blobs = sum(1 for e in session.tree if e.get("type") == "blob")
    trees = sum(1 for e in session.tree if e.get("type") == "tree")
    _stats["sessions_created"] += 1
    return {
        "token_resolved_via": (f"installation_id:{FAKE_INSTALLATION_ID}  (installation-scoped)"),
        "tree_entries": len(session.tree),
        "blobs": blobs,
        "trees": trees,
    }


def _extract_read_file(content: Any, args: Dict[str, Any]) -> Dict[str, Any]:
    size = len(content) if isinstance(content, str) else 0
    # _last_file_cache_hit reflects the _get_cached_file call inside read_file.
    # It is None for the very first call (tree cache lookup runs first).
    cache_status = "MISS" if not _last_file_cache_hit else "HIT"
    source = "vcs_api" if not _last_file_cache_hit else "redis_l1"
    return {
        "cache": f"{cache_status}  source={source}",
        "size": f"{size} bytes",
    }


def _extract_read_files_batch(result: Any, args: Dict[str, Any]) -> Dict[str, Any]:
    paths = args.get("paths", [])
    if isinstance(paths, str):
        # Already sanitised to a summary string for large lists
        batch_size = "?"
    else:
        batch_size = len(paths)
    fetched = len(result) if isinstance(result, dict) else 0
    return {
        "batch_size": batch_size,
        "fetched": fetched,
        "skipped": (batch_size - fetched) if isinstance(batch_size, int) else "?",
    }


def _extract_register(_result: Any, args: Dict[str, Any]) -> Dict[str, Any]:
    ctx = args.get("context", "")
    # args["context"] has already been sanitised by _sanitise_value to a concise string
    return {
        "project_id": args.get("project_id"),
        "context": ctx,
    }


def _extract_unregister(_result: Any, args: Dict[str, Any]) -> Dict[str, Any]:
    _stats["sessions_cleaned"] += 1
    return {"project_id": args.get("project_id"), "status": "cleaned"}


def _extract_vfs_read_file(content: Any, args: Dict[str, Any]) -> Dict[str, Any]:
    dispatched = isinstance(content, str) and not content.startswith("ERROR")
    size = len(content) if dispatched else 0
    return {
        "dispatched_to_session": dispatched,
        "content_length": f"{size} bytes",
    }


# ---------------------------------------------------------------------------
# Apply monkey-patches
# ---------------------------------------------------------------------------


def _apply_patches(svc_cls: Any, vfs_module: Any) -> None:
    """Wrap VCSContentService methods and vfs_tools functions with traces."""

    # --- VCSContentService methods ---
    svc_cls.init_repo_session = trace("VCSContentService.init_repo_session", _extract_init_session)(
        svc_cls.init_repo_session
    )

    svc_cls.read_file = trace("VCSContentService.read_file", _extract_read_file)(svc_cls.read_file)

    svc_cls.read_files_batch = trace("VCSContentService.read_files_batch", _extract_read_files_batch)(
        svc_cls.read_files_batch
    )

    # --- vfs_tools module-level functions ---
    vfs_module.register_vfs_context = trace("vfs_tools.register_vfs_context", _extract_register)(
        vfs_module.register_vfs_context
    )

    vfs_module.unregister_vfs_context = trace("vfs_tools.unregister_vfs_context", _extract_unregister)(
        vfs_module.unregister_vfs_context
    )

    vfs_module.vfs_read_file = trace("vfs_tools.vfs_read_file", _extract_vfs_read_file)(vfs_module.vfs_read_file)


# ---------------------------------------------------------------------------
# Simulated run
# ---------------------------------------------------------------------------

_OWNER = "acme-corp"
_REPO = "payments-service"
_ORG_ID = 42
_PROJECT_ID = 7


async def run_simulation(
    svc: Any,
    vfs_module: Any,
    vfs_session_module: Any,
) -> None:
    """Simulate a full VFS analysis lifecycle using mocked VCS calls."""
    ref = "abc123def456abcd"
    full_name = f"{_OWNER}/{_REPO}"
    analysis_id = f"sim-{uuid.uuid4().hex[:8]}"

    # In JSON mode all human-readable lines go to stderr so stdout stays pure JSON.
    _info = sys.stderr if _json_mode else sys.stdout
    print(
        f"[INFO] Simulated VFS trace  project_id={_PROJECT_ID}  repo={full_name}@{ref[:8]}  analysis_id={analysis_id}",
        file=_info,
    )
    print("=" * 70, file=_info)

    # 1. Initialise a repo session (fetches tree via mock plugin)
    session = await svc.init_repo_session(_ORG_ID, _OWNER, _REPO, ref, "github")

    # 2. Register VFS context (makes tools aware of the session)
    ctx = vfs_session_module.VFSAnalysisContext(analysis_id=analysis_id)
    ctx.sessions[full_name] = session
    vfs_module.register_vfs_context(_PROJECT_ID, ctx)

    # 3. Single file read via service (cache miss → VCS API call)
    await svc.read_file(session, "src/auth.py")

    # 4. Same file via vfs_tools (dispatches to service → cache hit)
    await vfs_module.vfs_read_file(_PROJECT_ID, full_name, "src/auth.py")

    # 5. Batch read (3 files; all misses on first access)
    await svc.read_files_batch(session, ["src/main.py", "src/models.py", "src/config.py"])

    # 6. New file via vfs_tools (cache miss)
    await vfs_module.vfs_read_file(_PROJECT_ID, full_name, "src/utils.py")

    # 7. Repeat read via service to demonstrate cache hit
    await svc.read_file(session, "src/main.py")

    # 8. Cleanup — unregister context at analysis end
    vfs_module.unregister_vfs_context(_PROJECT_ID)


# ---------------------------------------------------------------------------
# Real-credential mode (stub)
# ---------------------------------------------------------------------------


async def run_real() -> None:
    """Placeholder for running against live VCS.  Implement with real config."""
    print("[INFO] Real mode: requires GITHUB_TOKEN / ANTHROPIC_API_KEY in env.")
    print("[INFO] Configure org_id, owner, repo, ref, and provider below,")
    print("[INFO] then remove this NotImplementedError.")
    raise NotImplementedError(
        "Real mode is not yet wired. Edit run_real() in this script to supply live credentials and repo details."
    )


# ---------------------------------------------------------------------------
# Output
# ---------------------------------------------------------------------------


def _print_summary(total_dur: float) -> None:
    tree = _stats["api_calls_tree"]
    files = _stats["api_calls_file"]
    total = tree + files
    print("\n" + "=" * 70)
    print("[SUMMARY]")
    print(f"  Total API calls:   {total} ({tree} tree + {files} files)")
    print(f"  Cache hits:        {_stats['cache_hits']}")
    print(f"  Cache misses:      {_stats['cache_misses']}")
    print(f"  Total duration:    {total_dur:.3f}s")
    print(f"  Sessions created:  {_stats['sessions_created']}")
    print(f"  Sessions cleaned:  {_stats['sessions_cleaned']}")
    print("=" * 70)


def _print_json() -> None:
    def _serialise(ev: Dict[str, Any]) -> Dict[str, Any]:
        return {
            "label": ev["label"],
            "timestamp_offset_s": round(ev["timestamp"] - _script_start, 4),
            "args": {k: str(v) for k, v in ev.get("args", {}).items()},
            "result": {k: str(v) for k, v in ev.get("result", {}).items()},
            "duration_s": ev.get("duration_s"),
            "error": ev.get("error"),
        }

    print(json.dumps([_serialise(e) for e in _events], indent=2))


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------


def _resolve_backend_path() -> str:
    """Walk up the directory tree to find the backend/ package root."""
    here = os.path.abspath(__file__)
    # Expected layout: backend/tests/manual/debug_vfs_trace.py
    # → backend/ is three directories up from this file
    return os.path.normpath(os.path.join(here, "..", "..", ".."))


def main() -> None:
    global _filter_label, _json_mode

    parser = argparse.ArgumentParser(
        prog="debug_vfs_trace",
        description=(
            "VFS Pipeline Debug Trace — monkey-patches the VFS stack and "
            "runs a simulated analysis to produce a structured call trace."
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=__doc__,
    )
    parser.add_argument(
        "--real",
        action="store_true",
        help="Run against real VCS (requires credentials in env)",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        dest="json_output",
        help="Output entire trace as a JSON array (for CI ingestion)",
    )
    parser.add_argument(
        "--filter",
        metavar="LABEL",
        default=None,
        help=("Show only trace events whose label contains LABEL (e.g. --filter read_file)"),
    )
    args = parser.parse_args()

    _filter_label = args.filter
    _json_mode = args.json_output

    # ------------------------------------------------------------------
    # Ensure the backend package directory is on sys.path
    # ------------------------------------------------------------------
    backend_path = _resolve_backend_path()
    if backend_path not in sys.path:
        sys.path.insert(0, backend_path)

    # ------------------------------------------------------------------
    # Import backend modules (fail fast with a clear message)
    # ------------------------------------------------------------------
    try:
        import project_analysis.vfs_session as vfs_session_module
        import project_analysis.vfs_tools as vfs_module
        from services.vcs_content_service import VCSContentService  # noqa: F401
    except ImportError as exc:
        print(f"[ERROR] Could not import backend modules: {exc}", file=sys.stderr)
        print(
            "[ERROR] Run from the platform root, e.g.:",
            file=sys.stderr,
        )
        print(
            "[ERROR]   python backend/tests/manual/debug_vfs_trace.py",
            file=sys.stderr,
        )
        sys.exit(1)

    # Re-import after path is set so the class reference is live
    from services.vcs_content_service import VCSContentService  # noqa: F811

    # ------------------------------------------------------------------
    # Apply monkey-patches to the imported class / module
    # ------------------------------------------------------------------
    _apply_patches(VCSContentService, vfs_module)

    # ------------------------------------------------------------------
    # Run
    # ------------------------------------------------------------------
    t0 = time.monotonic()

    if args.real:
        asyncio.run(run_real())
    else:
        # Build service with in-memory mock redis
        mock_redis = _MockRedis()
        svc = VCSContentService(redis_client=mock_redis)

        # Patch internal helpers so no real VCS or Redis calls escape
        _mock_plugin_inst = _MockPlugin()
        _mock_rl = _MockRateLimiter()

        async def _patched_get_plugin_and_token(self: Any, org_id: int, repo_full_name: Optional[str] = None):
            return _mock_plugin_inst, FAKE_TOKEN

        def _patched_get_rate_limiter(self: Any) -> _MockRateLimiter:
            return _mock_rl

        # Patch _get_cached_file so _last_file_cache_hit is set correctly
        # even when called from inside the already-wrapped read_file.
        import services.vcs_content_service as _vcs_mod

        _orig_get_cached_file = VCSContentService._get_cached_file

        async def _patched_get_cached_file(self: Any, key: str) -> Optional[str]:
            global _last_file_cache_hit
            result = await _orig_get_cached_file(self, key)
            _last_file_cache_hit = result is not None
            return result

        svc._get_plugin_and_token = (  # type: ignore[method-assign]
            _patched_get_plugin_and_token.__get__(svc, VCSContentService)
        )
        svc._get_rate_limiter = (  # type: ignore[method-assign]
            _patched_get_rate_limiter.__get__(svc, VCSContentService)
        )
        svc._get_cached_file = (  # type: ignore[method-assign]
            _patched_get_cached_file.__get__(svc, VCSContentService)
        )

        # Point the module-level singleton to our mock service so that
        # vfs_tools.vfs_read_file (which calls get_vcs_content_service())
        # resolves to the same patched instance.
        _vcs_mod._instance = svc  # type: ignore[attr-defined]

        asyncio.run(run_simulation(svc, vfs_module, vfs_session_module))

    total_dur = time.monotonic() - t0

    if _json_mode:
        _print_json()
    else:
        _print_summary(total_dur)


if __name__ == "__main__":
    main()
