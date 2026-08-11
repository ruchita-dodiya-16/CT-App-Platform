# App — Full Stack (Frontend + Backend)

This project provides a Python backend (FastAPI + SQLAlchemy + Alembic) and a JavaScript frontend (Vite + Tailwind).
It uses PostgreSQL as the database.

---

## 🚀 Getting Started

To get started with local development, environment mapping, and integration setups, please refer to our comprehensive documentation:

- **[Quick Start & Setup Guide](docs/For-Developers/QUICK_START.md)**: End-to-end instructions for running the DB, Backend, Frontend, Celery and configuring `.env` variables via Docker and native tools.
- **[Integration Guides](docs/README.md#for-developers)**: Setup instructions for Azure DevOps, GitHub, Slack, Cursor, and Claude.

For a full index of all product documentation, see the **[Documentation Hub](docs/README.md)**.

## Running the App

## Architecture Overview

CognitivTrust Platform uses a **zero-clone Virtual File System (VFS)** for all project and PR analysis. Rather than cloning repositories locally, the platform streams file content on-demand through VCS provider APIs (GitHub, Azure DevOps) and caches it in Redis — eliminating disk I/O and enabling horizontally-scalable analysis workers.

Key components:
- **`VCSContentService`** — fetches repo trees and file blobs via provider APIs with adaptive rate limiting
- **`VFSSessionManager`** — manages per-analysis-run repo sessions (one per repo, created at job start)
- **`VFSAnalysisContext`** — injects VFS session handles into AI agents so they can read source files without a local checkout
- **`VCSRateLimiter`** — adaptive backoff across all VCS API calls

For architecture details see [Zero-Clone VCS Gateway](docs/features/project-analysis/zero-clone-vcs-gateway.md).

### Running the App

### 1. Using `main.py`

```bash
python main.py
```

This will start both:

- Backend at: [http://127.0.0.1:8000](http://127.0.0.1:8000)
- Frontend at: [http://localhost:5173](http://localhost:5173)

### 2. Run separately (alternative)

**Backend:**

```bash
uvicorn backend.api.app:app --reload --host 127.0.0.1 --port 8000
```

**Frontend:**

```bash
cd frontend
npm run dev
```
