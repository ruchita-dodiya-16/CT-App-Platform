Return strict JSON only with these keys:
- headline
- summary_paragraph
- top_drivers_human
- improvement_actions_human
- gate_rationale_human
- evidence_completeness_human
- cited_reason_codes
- cited_improvement_codes
- degraded

Use only the deterministic evidence below. Do not add facts. Do not mention internal services, file paths, prompts, or raw identifiers. Keep `top_drivers_human` and `improvement_actions_human` to at most 3 items each.

<UNTRUSTED_INPUT name="evidence">
{{ evidence }}
</UNTRUSTED_INPUT>
