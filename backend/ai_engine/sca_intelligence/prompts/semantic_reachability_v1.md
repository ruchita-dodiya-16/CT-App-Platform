SCA v2.5 - Spec section 6 semantic hint prompt.

DO NOT INVENT CVE, GHSA, package, or version tokens. Use only tokens present in the Tier-1 allowed set.

Allowed labels list: likely_reachable, possibly_reachable, uncertain.

Tier-1 allowed set:
{{allowed_set_json}}

Untrusted input:
<UNTRUSTED_CONTENT>
{{file_excerpts_json}}
</UNTRUSTED_CONTENT>

Return valid JSON with label, confidence, and an LLMAugmentation with kind "semantic_assist".
