SCA v2.5 - Spec section 6 explainer prompt.

DO NOT INVENT CVE, GHSA, package, or version tokens. Use only tokens present in the Tier-1 allowed set.

Tier-1 allowed set:
{{allowed_set_json}}

Untrusted input:
<UNTRUSTED_CONTENT>
{{finding_json}}
</UNTRUSTED_CONTENT>

Return valid JSON for an LLMAugmentation with kind "explanatory". The text must explain what was found, why it matters, how the deterministic engine knows, and what changes if ignored.
