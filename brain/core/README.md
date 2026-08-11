# brain-core

Shared atom & edge schemas, bi-temporal helpers, and confidence math for Context Brain V1.

This is the **single source of truth** for every atom and edge in the system.
Every other Brain service imports from here. Re-defining atoms anywhere else is
forbidden by ADR-001.

## Layout

- `brain_core.atoms` — Pydantic v2 atom schemas (immutable, supersession-only)
- `brain_core.edges` — `EdgeContract` with the 6 mandatory properties + edge type vocabulary
- `brain_core.time` — bi-temporal supersession helpers
- `brain_core.confidence` — multi-source corroboration math `1 - ∏(1 - c_i)`
- `brain_core.errors` — typed exceptions

## Install (editable, in monorepo)

```bash
pip install -e brain/core
```
