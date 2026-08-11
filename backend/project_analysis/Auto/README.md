# Fix Pattern Registry (Deterministic)

Production-grade deterministic fix engine for security findings.

## Structure

- `fix_engine/core/`: typed models, interfaces, edit/diff utilities
- `fix_engine/languages/`: Python + JavaScript + TypeScript handlers
- `fix_engine/patterns/`: concrete fix patterns with AST + regex fallback matching
- `fix_engine/engine/`: registry, matcher, transformer, orchestrator
- `fix_engine/validators/`: syntax/import/semantic validation
- `tests/`: unit tests for matching and transformation behavior

## Run Example

```bash
python backend/project_analysis/Auto/example_usage.py
```

## Run Tests

```bash
pytest backend/project_analysis/Auto/tests -q
```
