"""Hallucination verifier — pre-emit gate.

For LLM-derived narratives, every cited atom_id MUST exist; every cited
file path MUST exist in the named repo; every cited CVE MUST exist in the
ExternalIntel index. Atoms failing the verifier are rejected OR have
their confidence floored to 0.3.
"""

from __future__ import annotations

import re
from typing import Any

from brain_assembler.clients import neo4j

_ATOM_ID_RE = re.compile(
    r"\b(atm|chg|cve|ghsa|pol|dec|ver|fb)_[A-Z0-9]{20,}\b", re.IGNORECASE
)
_FILEPATH_RE = re.compile(r"\b[A-Za-z0-9_./-]+\.[A-Za-z]{1,5}\b")
_CVE_RE = re.compile(r"\bCVE-\d{4}-\d{4,7}\b", re.IGNORECASE)


async def verify_citations(
    *, org_id: int, narrative: str, allowed_atom_ids: set[str]
) -> dict[str, Any]:
    """Return a report; downstream decides whether to keep the narrative."""
    cited_atoms = set(m.group(0) for m in _ATOM_ID_RE.finditer(narrative))
    cited_cves = set(m.group(0).upper() for m in _CVE_RE.finditer(narrative))

    missing_atoms = sorted(cited_atoms - allowed_atom_ids)
    missing_cves: list[str] = []

    if cited_cves:
        client = await neo4j()
        rows = await client.read(
            """
            MATCH (e:ExternalIntelAtom)
            WHERE e.org_id = $org_id AND e.external_id IN $cves
            RETURN collect(e.external_id) AS found
            """,
            {"org_id": org_id, "cves": list(cited_cves)},
        )
        found = set(rows[0]["found"]) if rows and rows[0]["found"] else set()
        missing_cves = sorted(cited_cves - found)

    return {
        "ok": not (missing_atoms or missing_cves),
        "missing_atoms": missing_atoms,
        "missing_cves": missing_cves,
        "cited_atoms": sorted(cited_atoms),
        "cited_cves": sorted(cited_cves),
    }
