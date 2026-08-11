"""brain-embedder — text → vector(1024).

Default backend: Voyage code-3 via HTTPS. Air-gapped backend: BGE-M3 served
by vLLM. The wrapper exposes one route — `POST /embed` — and a warm pool
that round-robins over N backends with a least-busy router.
"""
