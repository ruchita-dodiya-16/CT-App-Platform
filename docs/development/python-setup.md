---
title: Python Development Environment
tags: [python, pyenv, venv, testing, setup, backend, brain]
---

# Python Development Environment

This guide describes how to reproduce the Python environment used for backend tests, Brain package development, and Git hooks (`pre-commit`, `pre-push`).

## Requirements

| Component | Version | Source |
|-----------|---------|--------|
| Python | **3.12+** | `backend/Dockerfile`, `docs/development/quick-start.md` |
| Brain packages | **≥ 3.11** | `backend/brain/*/pyproject.toml` |
| Docker | Running | Testcontainers (Postgres), pre-push Redis |

The repo pins **Python 3.12.10** via `.python-version` (repo root and `backend/`).

## One-time setup (Linux / macOS)

### 1. Install pyenv and Python 3.12

```bash
# Build deps (Debian/Ubuntu example)
sudo apt-get install -y build-essential libssl-dev zlib1g-dev \
  libbz2-dev libreadline-dev libsqlite3-dev curl git \
  libncursesw5-dev xz-utils tk-dev libxml2-dev libxmlsec1-dev \
  libffi-dev liblzma-dev

# Install pyenv
curl -fsSL https://pyenv.run | bash

# Add to ~/.bashrc (installer prints these lines):
export PYENV_ROOT="$HOME/.pyenv"
[[ -d $PYENV_ROOT/bin ]] && export PATH="$PYENV_ROOT/bin:$PATH"
eval "$(pyenv init - bash)"
eval "$(pyenv virtualenv-init -)"

# Restart shell, then:
pyenv install 3.12.10
cd platform/backend
pyenv local 3.12.10
```

### 2. Create the virtual environment

```bash
cd backend
python -m venv .venv
source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install --upgrade pip setuptools wheel
pip install -r requirements.txt -r requirements-test.txt
pip install pre-commit
```

### 3. Install Brain packages (optional — for local Brain/linker tests)

```bash
# From repo root, with backend/.venv activated
pip install -e backend/brain/core
pip install -e backend/brain/linkers
pip install -e backend/brain/assembler
pip install -e backend/brain/api[dev]
python -m spacy download en_core_web_sm
```

Brain integration/e2e tests that need Neo4j, Redpanda, and Postgres run inside Docker — see [Testing Guide](testing.md#brain--prs-tests).

### 4. Install Git hooks

```bash
# From repo root
sh scripts/install-hooks.sh
```

This sets `core.hooksPath` to `.githooks/` and enables:

| Hook | Trigger | What it runs |
|------|---------|--------------|
| `pre-commit` | `git commit` | Lint/format via `pre-commit` (uses `backend/.venv` when present) |
| `pre-push` | `git push` | Backend pytest + coverage ≥ 87% (uses `backend/.venv`, Docker for Postgres/Redis) |

Skip when needed:

```bash
SKIP_BACKEND_TESTS=1 git push
git commit --no-verify
```

## Verify the environment

```bash
cd backend
source .venv/bin/activate

python --version          # Python 3.12.10
pip --version
pip check                 # note any optional OTel version warnings from Brain extras

# Fast unit suites (no full stack)
python -m pytest ../backend/brain/linkers/tests/test_readiness_scorer_pure.py -q
python -m pytest project_analysis/Auto/tests -q

# Full backend suite (Docker required; ~30–90 min)
export PYTEST_EPHEMERAL_POSTGRES=1
export REDIS_URL=redis://localhost:6379/0
export RATE_LIMIT_ENABLED=false
python -m pytest tests/ -q --timeout=120
```

Pre-push runs the same backend suite with coverage gates — see `.githooks/pre-push`.

## Test matrix

| Suite | Command | Infra |
|-------|---------|-------|
| Platform backend | `cd backend && python -m pytest tests/ -q` | Docker (Testcontainers Postgres + Redis) |
| Brain linkers (pure) | `cd backend/brain/linkers && python -m pytest tests/test_readiness_scorer_pure.py -q` | None |
| Brain API v2 | `cd backend/brain/api && python -m pytest tests/v2/ -v` | Mocks only |
| project_analysis | `python -m pytest backend/project_analysis/Auto/tests -q` | None |
| Brain unit/integration/e2e | `make brain-test-unit` (etc.) | Full Brain Docker stack |
| Frontend | `cd frontend && npm test` | Node 20+ |
| IDE hook protocol | `cd extension/tests/hook-protocol && node run-all.js` | Node only |

## Troubleshooting

**`pre-commit` not found on commit**

Install into the project venv (`pip install pre-commit`). The `.githooks/pre-commit` hook prefers `backend/.venv/bin/python`.

**Pre-push: Docker not running**

Start Docker Desktop / Engine. The hook starts an ephemeral Redis container and uses Testcontainers for Postgres.

**Wrong Python version**

Ensure `pyenv local 3.12.10` in `backend/` and activate `.venv` before installing deps. Re-create the venv if it was built with an older interpreter:

```bash
rm -rf .venv && python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt -r requirements-test.txt pre-commit
```

**pytest version note**

`requirements-test.txt` pins `pytest==7.4.3`. Installing `brain-api[dev]` may upgrade pytest; backend tests generally work with pytest 8–9, but for strict parity with CI pins, reinstall: `pip install pytest==7.4.3`.

## See also

- [Testing Guide](testing.md)
- [Quick Start](quick-start.md)
- `scripts/install-hooks.sh`
