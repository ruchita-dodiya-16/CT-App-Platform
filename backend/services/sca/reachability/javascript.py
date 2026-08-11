"""JavaScript / TypeScript static reachability via deterministic regex parsing.

No runtime instrumentation, no LLM, no third-party JS parser. Tracks local
bindings introduced by ``import`` / ``require`` and records evidence for
imports, calls, and attribute access.
"""

from __future__ import annotations

import re

from services.sca.models import StaticReachabilityEvidence
from services.sca.reachability.patterns import excerpt

_IMPORT_DEFAULT_RE = re.compile(r"""\bimport\s+(?P<binding>[A-Za-z_$][\w$]*)\s+from\s+["'](?P<module>[^"']+)["']""")
_IMPORT_NAMED_RE = re.compile(
    r"""\bimport\s*(?:\*\s*as\s+(?P<ns>[A-Za-z_$][\w$]*))?\s*\{(?P<names>[^}]*)\}\s*from\s*["'](?P<module>[^"']+)["']"""
)
_IMPORT_NAMESPACE_RE = re.compile(
    r"""\bimport\s+\*\s+as\s+(?P<binding>[A-Za-z_$][\w$]*)\s+from\s+["'](?P<module>[^"']+)["']"""
)
_IMPORT_BARE_RE = re.compile(r"""\bimport\s+["'](?P<module>[^"']+)["']""")
_REQUIRE_RE = re.compile(
    r"""(?:const|let|var)\s+(?P<binding>[A-Za-z_$][\w$]*)\s*=\s*require\s*\(\s*["'](?P<module>[^"']+)["']\s*\)"""
)
_REQUIRE_DESTRUCT_RE = re.compile(
    r"""(?:const|let|var)\s*\{(?P<names>[^}]*)\}\s*=\s*require\s*\(\s*["'](?P<module>[^"']+)["']\s*\)"""
)
_REQUIRE_BARE_RE = re.compile(r"""\brequire\s*\(\s*["'](?P<module>[^"']+)["']\s*\)""")
_DYNAMIC_IMPORT_RE = re.compile(r"""\bimport\s*\(\s*["'](?P<module>[^"']+)["']\s*\)""")
_REQUIRE_RESOLVE_RE = re.compile(r"""\brequire\.resolve\s*\(\s*["'](?P<module>[^"']+)["']\s*\)""")

_BINDING_TOKEN_RE = re.compile(r"\b([A-Za-z_$][\w$]*)\b")


def _module_root(module: str) -> str:
    if not module:
        return module
    if module.startswith(("./", "../", "/")):
        return module
    if module.startswith("@"):
        parts = module.split("/", 2)
        if len(parts) >= 2:
            return f"{parts[0]}/{parts[1]}"
        return module
    return module.split("/", 1)[0]


def _split_named(names: str) -> list[tuple[str, str]]:
    """Return a list of (imported, alias) pairs from inside ``{...}``."""
    out: list[tuple[str, str]] = []
    for raw in names.split(","):
        token = raw.strip()
        if not token:
            continue
        if " as " in token:
            imported, _, alias = token.partition(" as ")
            out.append((imported.strip(), alias.strip()))
        else:
            out.append((token, token))
    return out


def collect_evidence(
    *,
    path: str,
    content: str,
    candidate_to_keys: dict[str, set[str]],
) -> dict[str, list[StaticReachabilityEvidence]]:
    """Return finding_key -> evidence list for a single JS/TS file."""
    out: dict[str, list[StaticReachabilityEvidence]] = {}
    if not content:
        return out
    lines = content.splitlines()

    bindings_to_keys: dict[str, set[str]] = {}
    for line_index, line in enumerate(lines, start=1):
        for match in _IMPORT_DEFAULT_RE.finditer(line):
            module = _module_root(match.group("module"))
            keys = candidate_to_keys.get(module) or set()
            if not keys:
                continue
            binding = match.group("binding")
            bindings_to_keys.setdefault(binding, set()).update(keys)
            _record(out, keys, "import", path, line_index, binding, line)
        for match in _IMPORT_NAMESPACE_RE.finditer(line):
            module = _module_root(match.group("module"))
            keys = candidate_to_keys.get(module) or set()
            if not keys:
                continue
            binding = match.group("binding")
            bindings_to_keys.setdefault(binding, set()).update(keys)
            _record(out, keys, "import", path, line_index, binding, line)
        for match in _IMPORT_NAMED_RE.finditer(line):
            module = _module_root(match.group("module"))
            keys = candidate_to_keys.get(module) or set()
            if not keys:
                continue
            ns = match.group("ns")
            if ns:
                bindings_to_keys.setdefault(ns, set()).update(keys)
                _record(out, keys, "import", path, line_index, ns, line)
            for _, alias in _split_named(match.group("names") or ""):
                if alias:
                    bindings_to_keys.setdefault(alias, set()).update(keys)
                    _record(out, keys, "from_import", path, line_index, alias, line)
        for match in _IMPORT_BARE_RE.finditer(line):
            module = _module_root(match.group("module"))
            keys = candidate_to_keys.get(module) or set()
            if not keys:
                continue
            _record(out, keys, "import", path, line_index, None, line)
        for match in _REQUIRE_RE.finditer(line):
            module = _module_root(match.group("module"))
            keys = candidate_to_keys.get(module) or set()
            if not keys:
                continue
            binding = match.group("binding")
            bindings_to_keys.setdefault(binding, set()).update(keys)
            _record(out, keys, "require", path, line_index, binding, line)
        for match in _REQUIRE_DESTRUCT_RE.finditer(line):
            module = _module_root(match.group("module"))
            keys = candidate_to_keys.get(module) or set()
            if not keys:
                continue
            for _, alias in _split_named(match.group("names") or ""):
                if alias:
                    bindings_to_keys.setdefault(alias, set()).update(keys)
                    _record(out, keys, "require", path, line_index, alias, line)
        for match in _DYNAMIC_IMPORT_RE.finditer(line):
            module = _module_root(match.group("module"))
            keys = candidate_to_keys.get(module) or set()
            if not keys:
                continue
            _record(out, keys, "import", path, line_index, None, line)
        for match in _REQUIRE_RESOLVE_RE.finditer(line):
            module = _module_root(match.group("module"))
            keys = candidate_to_keys.get(module) or set()
            if not keys:
                continue
            _record(out, keys, "require", path, line_index, None, line)
        for match in _REQUIRE_BARE_RE.finditer(line):
            module = _module_root(match.group("module"))
            keys = candidate_to_keys.get(module) or set()
            if not keys:
                continue
            _record(out, keys, "require", path, line_index, None, line)

    if bindings_to_keys:
        for line_index, line in enumerate(lines, start=1):
            for token_match in _BINDING_TOKEN_RE.finditer(line):
                token = token_match.group(1)
                keys = bindings_to_keys.get(token)
                if not keys:
                    continue
                position_after = token_match.end()
                tail = line[position_after:]
                stripped = tail.lstrip()
                if stripped.startswith("("):
                    _record(out, keys, "call", path, line_index, token, line)
                elif stripped.startswith("."):
                    after_dot = stripped[1:]
                    attr_match = _BINDING_TOKEN_RE.match(after_dot)
                    if attr_match:
                        rest = after_dot[attr_match.end() :].lstrip()
                        evidence_kind = "call" if rest.startswith("(") else "attribute"
                        _record(
                            out,
                            keys,
                            evidence_kind,
                            path,
                            line_index,
                            f"{token}.{attr_match.group(1)}",
                            line,
                        )
    return out


def _record(
    out: dict[str, list[StaticReachabilityEvidence]],
    keys: set[str],
    kind: str,
    path: str,
    line: int,
    symbol: str | None,
    line_text: str,
) -> None:
    evidence = StaticReachabilityEvidence(
        kind=kind,  # type: ignore[arg-type]
        file=path,
        line=line,
        symbol=symbol,
        excerpt=excerpt(line_text),
    )
    for key in keys:
        bucket = out.setdefault(key, [])
        bucket.append(evidence)
