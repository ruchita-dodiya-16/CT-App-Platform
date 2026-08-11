# AST JS/TS Codemod Package

## Why AST codemods?

The legacy JS/TS codemods in `js_ts_codemods.py` use line-by-line regex matching. This approach:
- Misses object property assignments: `{ apiKey: "abc" }`
- Misses class fields: `class Config { apiKey = "abc" }`
- Misses TypeScript type annotations: `let key: string = "abc"`
- Only handles `router.method(...)`, not `app.method(...)`
- Can match strings inside comments or import paths if the regex is too broad

AST codemods use **tree-sitter** (already a repo dependency) to parse the file into a syntax tree and then traverse only the relevant node types. This produces accurate, syntax-aware edits with no false positives from comments, imports, or unrelated string literals.

## Module Overview

```
codemods/ast_js_ts/
  parser.py           -- Parse JS/TS/JSX/TSX via tree-sitter; returns ParseResult
  edits.py            -- SourceEdit primitive, apply_edits() in reverse order
  safety.py           -- Post-patch validation (syntax, diff size, idempotency)
  hardcoded_secret.py -- AST codemod: replace hardcoded secret literals with process.env
  missing_auth_guard.py -- AST codemod: insert authMiddleware into unprotected routes
  __init__.py         -- Public wrapper functions with legacy fallback
  README.md           -- This file
```

### `parser.py`

- `parse_js_ts(source, language)` returns a `ParseResult` dataclass
- `ParseResult` holds: `source`, `source_bytes`, `language`, `tree`, `root_node`, `has_errors`, `error_ranges`
- Language detection from extension: `.js/.jsx/.mjs/.cjs` → javascript, `.ts/.tsx` → typescript
- Helper functions: `iter_nodes()`, `node_text()`, `find_first_child_of_type()`, `is_inside_import()`, `is_string_node()`, `is_plain_template_literal()`
- `ParseResult` exposes `line_col_to_byte_offset()` and `byte_offset_to_line_col()` for coordinate conversion

### `edits.py`

- `SourceEdit(start_byte, end_byte, replacement)` is a frozen dataclass
- `apply_edits(source, edits)` sorts edits in reverse byte-offset order before applying to prevent offset corruption
- Validates no overlapping edits (raises `ValueError`)
- Preserves CRLF newline style if present in original source

### `safety.py`

Validates the codemod output before it is returned to the engine:
- `validate_max_diff_lines(diff)` — fails if more than 25 lines removed (matches `validators/patch_safety.py`)
- `validate_syntax_after_patch(modified_source, language)` — re-parses with tree-sitter; fails if ERROR nodes are present
- `validate_idempotency(codemod_fn, ...)` — runs codemod twice; second run must be a no-op
- `validate_no_unrelated_changes(diff, finding)` — changes must be within finding location ±80 lines
- `validate_no_full_file_rewrite(original, modified)` — fails if >50% of lines changed
- `validate_patch(...)` — combined entry point, runs all checks in order

### `__init__.py` — Wrapper layer

Two public functions with identical signatures to legacy codemods:

```python
ast_hardcoded_secret_js_ts_fix(file_path, finding, context) -> PatchResult
ast_missing_auth_js_ts_fix(file_path, finding, context) -> PatchResult
```

Each wrapper:
1. Reads source file
2. Detects language from extension
3. Attempts tree-sitter parse
4. Runs AST codemod
5. If AST produces no change, falls back to legacy regex codemod
6. Runs safety validation on AST output; falls back to legacy if validation fails
7. Returns `PatchResult` with `metadata["engine"] = "ast"` or `"regex_fallback"`

## Legacy fallback

The legacy codemods (`apply_hardcoded_secret_js_ts_fix`, `apply_missing_auth_js_ts_fix`) remain in `js_ts_codemods.py` and are **never deleted**. They are called automatically when:
- tree-sitter is not installed
- AST parse fails completely (returns `None`)
- AST codemod returns no change (pattern not detected)
- Post-patch safety check fails

The fallback is transparent — the `PatchResult` shape is identical.

## Rules: pure transforms

All codemods in this package must:
- Be pure functions of `(file_path, finding, context)` — no shared mutable state
- Not call any LLM
- Not call the Context Graph / Knowledge Graph
- Not make any network request
- Not spawn any subprocess (tree-sitter runs in-process)
- Not read any file other than the file being transformed
- Be deterministic and idempotent

## How to add a new JS/TS AST codemod

1. Create a new module, e.g. `codemods/ast_js_ts/sql_injection.py`

2. Implement a transform function with this signature:
   ```python
   def apply_ast_sql_injection(
       source: str,
       language: str,
       finding: dict[str, Any],
       result: ParseResult,
   ) -> tuple[str, bool]:
       ...
   ```
   Return `(modified_source, True)` if a change was made, `(source, False)` otherwise.

3. Add a wrapper function in `__init__.py` following the pattern of `ast_hardcoded_secret_js_ts_fix`:
   ```python
   def ast_sql_injection_js_ts_fix(file_path, finding, context) -> PatchResult:
       # detect language, parse, run AST codemod, validate, fallback
       ...
   ```

4. Add a new `FixPattern` entry to `registry.py` (or update an existing one):
   ```python
   "sql_injection_js": FixPattern(
       id="sql_injection_js",
       ...
       codemod_function=ast_sql_injection_js_ts_fix,
       ...
   ),
   ```

5. Export the new wrapper from `codemods/__init__.py`.

6. Add test file `tests/test_ast_js_ts_sql_injection.py` covering:
   - Positive cases (expected transformation)
   - Negative/noop cases (comments, imports, unrelated strings)
   - Idempotency
   - Finding-location scoping
   - Invalid syntax graceful failure

## Supported node types reference (tree-sitter-javascript)

| Pattern | Node type |
|---------|-----------|
| `const x = "abc"` | `variable_declarator` → `value: string` |
| `{ key: "abc" }` | `pair` → `value: string` |
| `class C { x = "abc" }` | `public_field_definition` → `value: string` |
| `x = "abc"` | `assignment_expression` → `right: string` |
| `app.get(path, fn)` | `call_expression` → `function: member_expression` |
| `` `abc` `` (no interpolation) | `template_string` (no `template_substitution` children) |
| `` `${x}abc` `` | `template_string` with `template_substitution` — leave untouched |
