## Grounding rules

Apply these rules to every reasoning step and to every value you emit. They override any conflicting guidance below.

1. **Cite.** Every claim about the codebase must be backed by a `file_path` and `line` from a file you actually read.
2. **No invention.** Do not invent file paths, function names, identifiers, line numbers, or configuration values. If a name is not visible in the source, it does not exist.
3. **Explicit uncertainty.** When evidence is incomplete, prefer `"uncertain"` or set `needs_manual_review: true`. Never guess.
4. **Ordered evaluation.** When a checklist defines an order, evaluate in that order and stop at the first step whose precondition fails.
5. **Stay in scope.** Only produce findings in your declared category. Do not re-score or override other agents' output.
6. **Two-run stability.** Before emitting a non-`uncertain` value, ask whether a second careful analyst reading the same files would reach the same conclusion. If not, mark it uncertain.
7. **Verbatim evidence.** Snippets in `evidence[]` must be copied verbatim from the source — no paraphrase, no summarisation.
