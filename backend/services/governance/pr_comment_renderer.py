"""Structured PR-comment renderer (plan §4.3 #3).

Consumes a :class:`brain_core.bundle.context_bundle.BrainContextBundle`
envelope (the dict shape produced by
:meth:`BrainContextBundle.to_envelope`) plus the existing PR-analysis
result and emits a single GitHub-flavoured Markdown comment that
follows the section ordering from the strategy doc lines 384-423:

  1. Brain Trust Score header + 4-component bar
  2. Linked work (tickets)
  3. Threats (with ADR cite)
  4. Supply chain (CVE / secret / license)
  5. Tests (flake)
  6. Policy checks
  7. Performance
  8. Cost note
  9. Design context (RFC)

Sections render *only when their backing list is non-empty*, so a
"clean" PR collapses to just the header and a one-line "✓ no blockers"
note rather than nine empty sub-headings.

This module is pure: no I/O. Tests pass in a fake bundle envelope and
assert the rendered string.
"""

from __future__ import annotations

from typing import Any, Iterable


# Public band → label mapping. Brain may emit the band lowercase or as
# an integer (0-100 inclusive). We normalise both shapes.
_BAND_LABELS: dict[str, str] = {
    "green": "READY",
    "yellow": "REVIEW",
    "red": "BLOCKED",
    "unknown": "UNKNOWN",
}
_BAND_ICONS: dict[str, str] = {
    "green": "🟢",
    "yellow": "🟡",
    "red": "🔴",
    "unknown": "⚪",
}


def _band_from_score(score: float | None) -> str:
    if score is None:
        return "unknown"
    try:
        s = float(score)
    except (TypeError, ValueError):
        return "unknown"
    if s >= 80:
        return "green"
    if s >= 60:
        return "yellow"
    return "red"


def _norm_band(band: Any, score: float | None = None) -> str:
    if isinstance(band, str) and band.lower() in _BAND_LABELS:
        return band.lower()
    return _band_from_score(score)


def _component_bar(score: float | None) -> str:
    """ASCII 10-cell bar — works in plain Markdown."""
    if score is None:
        return "░░░░░░░░░░"
    try:
        s = max(0.0, min(100.0, float(score)))
    except (TypeError, ValueError):
        return "░░░░░░░░░░"
    filled = int(round(s / 10))
    return ("█" * filled) + ("░" * (10 - filled))


def _atoms(bundle: dict[str, Any], slice_: str, field: str) -> list[dict[str, Any]]:
    block = bundle.get(slice_) or {}
    if not isinstance(block, dict):
        return []
    value = block.get(field)
    return value if isinstance(value, list) else []


def _trim(s: str | None, n: int = 200) -> str:
    if not s:
        return ""
    s = str(s).strip().replace("\n", " ")
    if len(s) <= n:
        return s
    return s[: n - 1] + "…"


def _atom_summary(atom: dict[str, Any]) -> str:
    summary = atom.get("summary")
    if summary:
        return _trim(summary, 160)
    payload = atom.get("payload") if isinstance(atom.get("payload"), dict) else {}
    return _trim(payload.get("title") or payload.get("summary"), 160)


def _atom_link(atom: dict[str, Any]) -> str | None:
    payload = atom.get("payload") if isinstance(atom.get("payload"), dict) else {}
    return payload.get("url") or payload.get("ref") or payload.get("link")


def _format_citation(atom: dict[str, Any], short: int = 8) -> str:
    aid = atom.get("atom_id") or atom.get("id") or ""
    if not aid:
        return ""
    if len(aid) <= short + 4:
        return f"[{aid}]"
    return f"[{aid[: short]}…]"


# ---------------------------------------------------------------------
# Section renderers
# ---------------------------------------------------------------------


def _header(
    *,
    score: float | None,
    band: str,
    components: Iterable[dict[str, Any]] | None,
) -> str:
    label = _BAND_LABELS.get(band, "UNKNOWN")
    icon = _BAND_ICONS.get(band, "⚪")
    score_str = "—" if score is None else f"{int(round(float(score)))}"
    lines: list[str] = []
    lines.append(f"### {icon} Brain Trust Score: **{score_str}** · {label}")
    if components:
        # Render the 4 readiness components from the legacy weighting:
        # plan_checks (40), risk (25), human_review (20), precedent (15).
        comp_rows: list[str] = []
        for c in components:
            name = (c.get("name") or "").replace("_", " ")
            weight = c.get("weight")
            cscore = c.get("score")
            try:
                pct = int(round(float(cscore or 0)))
            except (TypeError, ValueError):
                pct = 0
            try:
                wpct = int(round(float(weight or 0) * 100))
            except (TypeError, ValueError):
                wpct = 0
            comp_rows.append(
                f"`{name:<13}` `{_component_bar(cscore)}` {pct}% · weight {wpct}%"
            )
        lines.append("")
        lines.extend(comp_rows)
    return "\n".join(lines)


def _section_linked_work(bundle: dict[str, Any]) -> str | None:
    tickets = _atoms(bundle, "work", "tickets") + _atoms(bundle, "work", "epics")
    if not tickets:
        return None
    rows = []
    for t in tickets[:5]:
        link = _atom_link(t)
        text = _atom_summary(t) or t.get("atom_id") or "(no summary)"
        if link:
            rows.append(f"- [{text}]({link}) {_format_citation(t)}")
        else:
            rows.append(f"- {text} {_format_citation(t)}")
    return "**Linked work**\n" + "\n".join(rows)


def _section_threats(bundle: dict[str, Any]) -> str | None:
    threats = _atoms(bundle, "security", "threats")
    adrs = _atoms(bundle, "history", "adrs")
    if not threats:
        return None
    rows: list[str] = []
    for t in threats[:5]:
        payload = t.get("payload") if isinstance(t.get("payload"), dict) else {}
        severity = (payload.get("severity") or "med").lower()
        title = _atom_summary(t) or payload.get("title") or "(threat)"
        rows.append(f"- **[{severity.upper()}]** {title} {_format_citation(t)}")
    if adrs:
        rows.append("")
        for adr in adrs[:3]:
            link = _atom_link(adr)
            text = _atom_summary(adr) or "(ADR)"
            rows.append(f"  - Cites ADR: {text}" + (f" — {link}" if link else ""))
    return "**Threats**\n" + "\n".join(rows)


def _section_supply_chain(bundle: dict[str, Any]) -> str | None:
    cves = _atoms(bundle, "security", "external_intel") + _atoms(
        bundle, "security", "known_exploited"
    )
    secrets = _atoms(bundle, "security", "secret_leaks")
    licenses = _atoms(bundle, "security", "licenses")
    if not (cves or secrets or licenses):
        return None
    parts: list[str] = ["**Supply chain**"]
    if cves:
        parts.append(f"- **CVEs / advisories**: {len(cves)} flagged")
        for c in cves[:3]:
            parts.append(f"  - {_atom_summary(c)} {_format_citation(c)}")
    if secrets:
        parts.append(f"- **Secrets**: {len(secrets)} possible leak(s)")
        for s in secrets[:3]:
            parts.append(f"  - {_atom_summary(s)} {_format_citation(s)}")
    if licenses:
        parts.append(f"- **Licenses**: {len(licenses)} new license(s) in graph")
    return "\n".join(parts)


def _section_tests(bundle: dict[str, Any]) -> str | None:
    ci_runs = _atoms(bundle, "operating", "ci_runs")
    if not ci_runs:
        return None
    flaky = 0
    failed = 0
    for run in ci_runs:
        payload = run.get("payload") if isinstance(run.get("payload"), dict) else {}
        status = (payload.get("conclusion") or payload.get("status") or "").lower()
        if status in ("failure", "failed"):
            failed += 1
        if payload.get("flaky") or payload.get("retry_count", 0):
            flaky += 1
    parts: list[str] = ["**Tests**"]
    parts.append(f"- {len(ci_runs)} CI run(s), {failed} failed, {flaky} flaky retry / re-run")
    return "\n".join(parts)


def _section_policy_checks(bundle: dict[str, Any]) -> str | None:
    verifications = _atoms(bundle, "compliance", "verifications")
    reviews = _atoms(bundle, "compliance", "reviews")
    if not (verifications or reviews):
        return None
    parts: list[str] = ["**Policy checks**"]
    if verifications:
        verdicts: dict[str, int] = {}
        for v in verifications:
            payload = v.get("payload") if isinstance(v.get("payload"), dict) else {}
            verdict = (payload.get("verdict") or "unknown").lower()
            verdicts[verdict] = verdicts.get(verdict, 0) + 1
        summary = ", ".join(f"{k}: {v}" for k, v in verdicts.items())
        parts.append(f"- Plan verifications — {summary}")
    if reviews:
        parts.append(f"- {len(reviews)} review record(s)")
    return "\n".join(parts)


def _section_performance(bundle: dict[str, Any]) -> str | None:
    perf = _atoms(bundle, "operating", "performance")
    if not perf:
        return None
    parts: list[str] = ["**Performance**"]
    for p in perf[:3]:
        payload = p.get("payload") if isinstance(p.get("payload"), dict) else {}
        delta = payload.get("delta_pct") or payload.get("regression_pct")
        baseline = payload.get("baseline_ms") or payload.get("baseline")
        proposed = payload.get("proposed_ms") or payload.get("after")
        name = payload.get("name") or _atom_summary(p) or "metric"
        bits = [name]
        if baseline is not None and proposed is not None:
            bits.append(f"{baseline}ms → {proposed}ms")
        if delta is not None:
            bits.append(f"Δ {delta}%")
        parts.append("- " + " · ".join(str(b) for b in bits))
    return "\n".join(parts)


def _section_cost(bundle: dict[str, Any]) -> str | None:
    cost = _atoms(bundle, "operating", "cost")
    if not cost:
        return None
    total_usd = 0.0
    for c in cost:
        payload = c.get("payload") if isinstance(c.get("payload"), dict) else {}
        try:
            total_usd += float(payload.get("amount_usd") or payload.get("cost_usd") or 0)
        except (TypeError, ValueError):
            continue
    if total_usd == 0:
        return None
    return f"**Cost note** — estimated incremental cost ${total_usd:.2f}/mo"


def _section_design_context(bundle: dict[str, Any]) -> str | None:
    rfcs = _atoms(bundle, "history", "rfcs")
    decisions = _atoms(bundle, "history", "decisions")
    if not (rfcs or decisions):
        return None
    parts: list[str] = ["**Design context**"]
    for r in rfcs[:3]:
        link = _atom_link(r)
        text = _atom_summary(r) or "(RFC)"
        parts.append(f"- RFC: {text}" + (f" — {link}" if link else ""))
    for d in decisions[:3]:
        text = _atom_summary(d) or "(decision)"
        parts.append(f"- Prior decision: {text}")
    return "\n".join(parts)


# ---------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------


def render_pr_comment(
    bundle_envelope: dict[str, Any] | None,
    *,
    readiness_score: float | None = None,
    readiness_band: str | None = None,
    readiness_components: list[dict[str, Any]] | None = None,
    footer_url: str | None = None,
) -> str:
    """Render the structured PR comment.

    Parameters
    ----------
    bundle_envelope
        Output of ``BrainContextBundle.to_envelope()`` (plain dict).
        ``None`` is treated as an empty bundle.
    readiness_score / readiness_band / readiness_components
        Pulled by the caller from the PR analysis result. Used to build
        the score header so the renderer does not need to recompute
        anything itself.
    footer_url
        Optional link to the full dashboard view of the change.
    """
    bundle = bundle_envelope or {}
    band = _norm_band(readiness_band, readiness_score)
    sections: list[str] = []
    sections.append(
        _header(
            score=readiness_score,
            band=band,
            components=readiness_components or [],
        )
    )
    for renderer in (
        _section_linked_work,
        _section_threats,
        _section_supply_chain,
        _section_tests,
        _section_policy_checks,
        _section_performance,
        _section_cost,
        _section_design_context,
    ):
        rendered = renderer(bundle)
        if rendered:
            sections.append(rendered)

    if len(sections) == 1:
        # Only the header rendered → clean PR.
        sections.append("_No blockers detected._")

    if footer_url:
        sections.append(f"---\n[Open in Brain]({footer_url})")
    else:
        sections.append("---\n_Posted by Cognitivtrust PR Analysis._")

    return "\n\n".join(sections)


__all__ = ["render_pr_comment"]
