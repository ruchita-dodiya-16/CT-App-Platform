from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Literal

from packaging.specifiers import InvalidSpecifier, SpecifierSet
from packaging.version import InvalidVersion, Version


@dataclass(frozen=True)
class ParsedSpecifier:
    kind: Literal["exact", "range", "unpinned", "invalid"]
    exact_version: str | None


_PEP_503_RE = re.compile(r"[-_.]+")
_VERSION_RE = re.compile(r"\d+(?:\.\d+)*(?:[-+._a-zA-Z0-9]*)?")


def normalize_name(*, ecosystem: Literal["npm", "pypi"], name: str) -> str:
    raw = (name or "").strip().lower()
    if ecosystem == "pypi":
        return _PEP_503_RE.sub("-", raw).strip("-")
    if raw.startswith("@") and "/" in raw:
        scope, package = raw.split("/", 1)
        return f"{scope}/{package}"
    return raw


def parse_specifier(*, ecosystem: Literal["npm", "pypi"], specifier: str | None) -> ParsedSpecifier:
    value = (specifier or "").strip()
    if not value or value in {"*", "latest"}:
        return ParsedSpecifier(kind="unpinned", exact_version=None)
    if ecosystem == "pypi" and value.startswith("=="):
        version = value[2:].strip()
        return ParsedSpecifier(kind="exact", exact_version=version or None)
    if ecosystem == "npm" and re.fullmatch(_VERSION_RE, value):
        return ParsedSpecifier(kind="exact", exact_version=value)
    if ecosystem == "npm" and value.startswith("="):
        version = value[1:].strip()
        return ParsedSpecifier(kind="exact", exact_version=version or None)
    if any(token in value for token in ("<", ">", "~", "^", "*", ",")):
        return ParsedSpecifier(kind="range", exact_version=None)
    if _VERSION_RE.fullmatch(value):
        return ParsedSpecifier(kind="exact", exact_version=value)
    return ParsedSpecifier(kind="invalid", exact_version=None)


def _coerce_version(version: str | None) -> Version | None:
    if not version:
        return None
    try:
        return Version(version)
    except InvalidVersion:
        return None


def _version_key(version: str) -> tuple:
    parts = re.split(r"[.\-+_]", version)
    key: list[tuple[int, object]] = []
    for part in parts:
        if part.isdigit():
            key.append((0, int(part)))
        else:
            key.append((1, part))
    return tuple(key)


def _major(version: str | None) -> str | None:
    if not version:
        return None
    match = re.match(r"(\d+)", version)
    return match.group(1) if match else None


@dataclass(frozen=True)
class VersionInterval:
    lower: Version | None = None
    lower_inclusive: bool = True
    upper: Version | None = None
    upper_inclusive: bool = False
    exact: Version | None = None


def _specifier_to_interval(specifier: str | None) -> VersionInterval | None:
    value = (specifier or "").strip()
    if not value or value in {"*", "latest"}:
        return VersionInterval()
    if re.fullmatch(_VERSION_RE, value):
        exact = _coerce_version(value)
        return VersionInterval(exact=exact) if exact is not None else None
    if value.startswith("=") and not value.startswith(("==", ">=", "<=")):
        exact = _coerce_version(value[1:].strip())
        return VersionInterval(exact=exact) if exact is not None else None
    try:
        spec_set = SpecifierSet(value)
    except InvalidSpecifier:
        return None

    interval = VersionInterval()
    lower: Version | None = None
    lower_inclusive = True
    upper: Version | None = None
    upper_inclusive = False
    exact: Version | None = None

    for spec in spec_set:
        op = spec.operator
        version = _coerce_version(spec.version)
        if version is None:
            continue
        if op == "==":
            exact = version
        elif op == ">=":
            if lower is None or version > lower or (version == lower and not lower_inclusive):
                lower = version
                lower_inclusive = True
        elif op == ">":
            if lower is None or version >= lower:
                lower = version
                lower_inclusive = False
        elif op == "<=":
            if upper is None or version < upper or (version == upper and not upper_inclusive):
                upper = version
                upper_inclusive = True
        elif op == "<":
            if upper is None or version <= upper:
                upper = version
                upper_inclusive = False
        elif op == "~=":
            if lower is None or version > lower:
                lower = version
                lower_inclusive = True
            release = list(version.release)
            if len(release) == 1:
                upper_version = Version(f"{release[0] + 1}")
            else:
                upper_version = Version(".".join(str(part) for part in [release[0], release[1] + 1]))
            if upper is None or upper_version < upper:
                upper = upper_version
                upper_inclusive = False

    if exact is not None:
        interval = VersionInterval(exact=exact)
    else:
        interval = VersionInterval(
            lower=lower,
            lower_inclusive=lower_inclusive,
            upper=upper,
            upper_inclusive=upper_inclusive,
        )
    return interval


def _npm_specifier_to_interval(specifier: str | None) -> VersionInterval | None:
    value = (specifier or "").strip()
    if value.startswith("^"):
        base = _coerce_version(value[1:].strip())
        if base is None:
            return None
        major = base.release[0] if base.release else 0
        return VersionInterval(lower=base, lower_inclusive=True, upper=Version(f"{major + 1}.0.0"))
    if value.startswith("~"):
        base = _coerce_version(value[1:].strip())
        if base is None:
            return None
        release = list(base.release) + [0, 0]
        return VersionInterval(
            lower=base,
            lower_inclusive=True,
            upper=Version(f"{release[0]}.{release[1] + 1}.0"),
        )
    return _specifier_to_interval(value)


def _parse_osv_affected_interval(raw_range: str) -> VersionInterval | None:
    events = raw_range.split(":", 1)[1] if ":" in raw_range else raw_range
    introduced: Version | None = None
    fixed: Version | None = None
    last_affected: Version | None = None
    for event in events.split(","):
        key, _, value = event.partition(":")
        if not value:
            continue
        if key == "introduced":
            introduced = None if value in {"0", ""} else _coerce_version(value)
        elif key == "fixed":
            fixed = _coerce_version(value)
        elif key == "last_affected":
            last_affected = _coerce_version(value)
    if fixed is not None:
        return VersionInterval(lower=introduced, lower_inclusive=True, upper=fixed, upper_inclusive=False)
    if last_affected is not None:
        return VersionInterval(lower=introduced, lower_inclusive=True, upper=last_affected, upper_inclusive=True)
    if introduced is not None:
        return VersionInterval(lower=introduced, lower_inclusive=True)
    return None


def _contains(interval: VersionInterval, version: Version) -> bool:
    if interval.exact is not None:
        return version == interval.exact
    if interval.lower is not None:
        if version < interval.lower or (version == interval.lower and not interval.lower_inclusive):
            return False
    if interval.upper is not None:
        if version > interval.upper or (version == interval.upper and not interval.upper_inclusive):
            return False
    return True


def _intersects(left: VersionInterval, right: VersionInterval) -> bool:
    if left.exact is not None:
        return _contains(right, left.exact)
    if right.exact is not None:
        return _contains(left, right.exact)

    lower = left.lower
    lower_inclusive = left.lower_inclusive
    if right.lower is not None and (lower is None or right.lower > lower):
        lower = right.lower
        lower_inclusive = right.lower_inclusive
    elif right.lower is not None and lower is not None and right.lower == lower:
        lower_inclusive = left.lower_inclusive and right.lower_inclusive

    upper = left.upper
    upper_inclusive = left.upper_inclusive
    if right.upper is not None and (upper is None or right.upper < upper):
        upper = right.upper
        upper_inclusive = right.upper_inclusive
    elif right.upper is not None and upper is not None and right.upper == upper:
        upper_inclusive = left.upper_inclusive and right.upper_inclusive

    if lower is not None and upper is not None:
        if lower < upper:
            return True
        if lower == upper:
            return lower_inclusive and upper_inclusive
        return False
    return True


def _request_interval(*, ecosystem: Literal["npm", "pypi"], specifier: str | None) -> VersionInterval | None:
    if ecosystem == "npm":
        return _npm_specifier_to_interval(specifier)
    return _specifier_to_interval(specifier)


def version_satisfies_specifier(
    *,
    ecosystem: Literal["npm", "pypi"],
    version: str,
    specifier: str | None,
) -> bool:
    interval = _request_interval(ecosystem=ecosystem, specifier=specifier)
    parsed_version = _coerce_version(version)
    if interval is None or parsed_version is None:
        return False
    return _contains(interval, parsed_version)


def advisory_affects_request(
    *,
    ecosystem: Literal["npm", "pypi"],
    requested_specifier: str | None,
    resolved_version: str | None,
    affected_ranges: list[str],
    fixed_versions: list[str],
) -> bool:
    if resolved_version:
        return any(
            _contains(interval, version)
            for raw in affected_ranges
            if (interval := _parse_osv_affected_interval(raw)) is not None
            for version in [_coerce_version(resolved_version)]
            if version is not None
        )

    request = _request_interval(ecosystem=ecosystem, specifier=requested_specifier)
    if request is None:
        return False

    intervals = [interval for raw in affected_ranges if (interval := _parse_osv_affected_interval(raw)) is not None]
    if not intervals and fixed_versions:
        intervals = [
            VersionInterval(upper=fixed, upper_inclusive=False)
            for fixed in (_coerce_version(version) for version in fixed_versions)
            if fixed is not None
        ]
    return any(_intersects(request, interval) for interval in intervals)


def select_safer_version(
    *,
    ecosystem: Literal["npm", "pypi"],
    current_specifier: str | None,
    fixed_versions: list[str],
    available_versions: list[str],
    affected_ranges: list[str] | None = None,
) -> str | None:
    if not fixed_versions:
        return None
    parsed = parse_specifier(ecosystem=ecosystem, specifier=current_specifier)
    current_major = _major(parsed.exact_version)
    ordered_fixed = sorted(dict.fromkeys(fixed_versions), key=_version_key)
    ordered_available = sorted(dict.fromkeys(available_versions or []), key=_version_key, reverse=True)
    if affected_ranges:
        for version in ordered_available:
            if not version_satisfies_specifier(ecosystem=ecosystem, version=version, specifier=current_specifier):
                continue
            if not advisory_affects_request(
                ecosystem=ecosystem,
                requested_specifier=version,
                resolved_version=version,
                affected_ranges=affected_ranges,
                fixed_versions=fixed_versions,
            ):
                return version
    available = set(available_versions or [])
    candidates = [
        version
        for version in ordered_fixed
        if (not available or version in available)
        and (
            not current_specifier
            or version_satisfies_specifier(ecosystem=ecosystem, version=version, specifier=current_specifier)
        )
    ]
    if not candidates:
        candidates = [version for version in ordered_fixed if not available or version in available] or ordered_fixed
    if current_major is not None:
        for version in candidates:
            if _major(version) == current_major:
                return version
    return candidates[0]
