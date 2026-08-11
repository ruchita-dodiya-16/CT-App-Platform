SCA v2.5 - Spec section 6 PR comment prompt.

DO NOT INVENT CVE, GHSA, package, or version tokens. Use only tokens present in the Tier-1 allowed set. The deterministic verdict is authoritative.

Tier-1 allowed set:
{{allowed_set_json}}

Untrusted input:
<UNTRUSTED_CONTENT>
{{result_json}}
</UNTRUSTED_CONTENT>

Return valid JSON for an LLMAugmentation with kind "explanatory". The text must be concise markdown prose for a pull request summary.
