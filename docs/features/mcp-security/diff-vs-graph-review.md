---
title: Diff review vs graph review
tags: [mcp, secure_diff_review, secure_graph_review, sast, architecture]
---

# `secure_diff_review` vs `secure_graph_review`

Both tools run in the **pre-finalize** part of the agent loop: the model calls **`secure_diff_review`** on the unified diff it intends to show, then **`secure_graph_review`** when the change set spans files or cross-file behavior matters. They share the same **triage tree**, **false-positive playbook**, **PERIL** scorer, **category vocabulary**, and **suggested-pattern** machinery. They differ in **input shape**, **discovery engine**, and **what the LLM is allowed to decide**.

## Comparison

| Dimension | `secure_diff_review` | `secure_graph_review` |
|-----------|----------------------|------------------------|
| Input | Unified diff text (size capped per hunk and hunks per review) | Inline `files: [{ path, content }]`, capped by count and UTF-8 bytes |
| Discovery | Lexical / regex pre-scan plus LLM **candidate** generation | Python AST and JS/TS Tree-sitter graph plus a **deterministic rule catalog** |
| LLM role | Propose candidate findings (strict JSON) | **Verify** top findings on a bounded subgraph slice (TP / FP / uncertain) |
| Scope | Patch-local | Caller → callee → data store → external call paths |
| LLM calls | One per review, or one per hunk up to a small cap | Up to a configured cap (default 20), ordered by PERIL |

## When each is strongest

**Diff review** is optimized for what actually changed in the patch: dangerous APIs, obvious auth regressions, secrets in new lines, and plan/brief misalignment expressed in the diff text.

**Graph review** is optimized for **composition** problems: IDOR where ownership checks live in another module, SSRF hidden behind a helper, state transitions enforced in one route but not another, or secrets in a config module that the diff does not touch directly.

## Why they stay separate

- **Input boundary:** A diff does not carry the full neighboring files the model has in memory; graph review needs that inline corpus without exceeding diff-only budgets.
- **Cost control:** Verifying many graph findings is more expensive than one diff pass; running graph review **after** diff review spends verifier budget on changes that already passed a text gate.
- **LLM asymmetry:** The diff tool uses the LLM to **find** gaps rules might miss. The graph tool uses rules to **find** and the LLM only to **confirm or refute** — reducing ungrounded hallucinated findings.

## Shared behavior

- Same **`MCP_SECURITY_V1_ENABLED`** gate (tools absent when off).
- Same verdict thresholds at the PERIL layer (block / warn / ok semantics as implemented in services).
- Decisions recorded via **`record_security_decision`** can suppress repeat noise for both paths where the decision store applies.
