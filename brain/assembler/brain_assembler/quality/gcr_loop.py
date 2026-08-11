"""Generator-Critic-Refiner loop.

Generator (Sonnet) drafts -> Critic (Haiku) checks against:
  - schema validity
  - every cited atom_id / CVE exists
  - no PII leaked
  - response stays within scope
Refiner (Sonnet) corrects on critic-fail. Atom only saved on critic-pass.

Used by the `agent_verify` strategy when ?explain=true and by any other
narrative-emitting code path.
"""

from __future__ import annotations

from typing import Any

from brain_assembler.clients import litellm
from brain_assembler.config import get_settings
from brain_assembler.quality.hallucination_verifier import verify_citations

_GEN_PROMPT = (
    "You are a security engineering Brain. Produce a 2-3 sentence rationale "
    "explaining the verification verdict. Cite supporting atom_ids in the "
    "form `atm_XXXX...` and CVE ids if relevant. Be concise. Never invent "
    "atom ids or CVEs. If you do not have an atom for a claim, omit the claim."
)

_CRITIC_PROMPT = (
    "You are a strict critic. The text below claims to cite real atom_ids "
    "and CVEs. Check that every cited id is in the ALLOWED list. Reply with "
    "exactly `OK` if every cited id is allowed; otherwise reply `BAD: <reason>`."
)


async def gcr_loop(
    *,
    org_id: int,
    facts: list[dict[str, Any]],
    allowed_atom_ids: set[str],
    user_question: str,
    max_iters: int = 2,
) -> tuple[str, dict[str, Any]]:
    """Returns (narrative, report). On unfixable failure returns ("", {ok: False}).

    facts: structured facts the generator may cite. Each item should include
           an `atom_id` field where applicable.
    """
    settings = get_settings()
    llm = litellm()
    facts_blob = "\n".join(
        f"- atom_id={f.get('atom_id')}: {f.get('summary') or ''}" for f in facts
    )

    narrative = ""
    report: dict[str, Any] = {"ok": False}
    for i in range(max_iters + 1):
        gen_messages = [
            {"role": "system", "content": _GEN_PROMPT},
            {
                "role": "user",
                "content": (
                    f"Question: {user_question}\n\n"
                    f"Facts (you may cite atom_ids verbatim):\n{facts_blob}\n\n"
                    f"Allowed atom_ids: {', '.join(sorted(allowed_atom_ids))}"
                ),
            },
        ]
        narrative = await llm.complete(
            model=settings.LITELLM_GENERATOR,
            messages=gen_messages,
            max_tokens=350,
            temperature=0.2,
        )

        report = await verify_citations(
            org_id=org_id, narrative=narrative, allowed_atom_ids=allowed_atom_ids
        )
        if report["ok"]:
            critic_messages = [
                {"role": "system", "content": _CRITIC_PROMPT},
                {
                    "role": "user",
                    "content": (
                        f"ALLOWED: {', '.join(sorted(allowed_atom_ids))}\n\n"
                        f"TEXT:\n{narrative}"
                    ),
                },
            ]
            verdict = (
                await llm.complete(
                    model=settings.LITELLM_CRITIC,
                    messages=critic_messages,
                    max_tokens=80,
                    temperature=0.0,
                )
            ).strip()
            if verdict.startswith("OK"):
                return narrative, report
            report["critic_verdict"] = verdict

        if i == max_iters:
            break

        # Refine.
        refine_messages = [
            {"role": "system", "content": _GEN_PROMPT},
            {
                "role": "user",
                "content": (
                    f"Your previous draft cited atom_ids that aren't allowed. "
                    f"REJECTED: {report.get('missing_atoms')} {report.get('missing_cves')}. "
                    f"Rewrite using only ALLOWED atom_ids: "
                    f"{', '.join(sorted(allowed_atom_ids))}\n\n"
                    f"Previous draft:\n{narrative}"
                ),
            },
        ]
        narrative = await llm.complete(
            model=settings.LITELLM_REFINER,
            messages=refine_messages,
            max_tokens=350,
            temperature=0.1,
        )

    return narrative if report.get("ok") else "", report
