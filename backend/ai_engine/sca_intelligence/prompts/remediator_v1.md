SCA v2.5 - Spec section 6 remediator prompt.

DO NOT INVENT CVE, GHSA, package, or version tokens. Propose only version_upgrade, alternative, removal, or config_change candidates grounded in the Tier-1 allowed set. Never propose suppression.

Tier-1 allowed set:
{{allowed_set_json}}

Untrusted input:
<UNTRUSTED_CONTENT>
{{result_json}}
</UNTRUSTED_CONTENT>

Return valid JSON containing candidates. Each candidate must include kind, proposed_change, and an LLMAugmentation with kind "suggested_remediation".
