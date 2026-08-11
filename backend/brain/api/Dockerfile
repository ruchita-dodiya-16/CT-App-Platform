# Multi-stage; non-root; slim. ADR-009 + V1 §code-quality.
FROM python:3.11-slim AS base
ENV PYTHONUNBUFFERED=1 PIP_DISABLE_PIP_VERSION_CHECK=1 PIP_NO_CACHE_DIR=1 PIP_DEFAULT_TIMEOUT=300 UV_NO_CACHE=1 UV_SYSTEM_PYTHON=1
RUN apt-get update && apt-get install -y --no-install-recommends \
        curl ca-certificates build-essential \
    && rm -rf /var/lib/apt/lists/* \
    && pip install --no-cache-dir uv

FROM base AS builder
WORKDIR /build
COPY core /build/core
COPY linkers /build/linkers
COPY assembler /build/assembler
COPY api /build/api
# Install brain-core as a proper wheel first, then brain-api with --no-sources so
# uv ignores the [tool.uv.sources] editable=true spec (a dev-only convenience).
# Without --no-sources uv reinstalls brain_core as an editable reference pointing
# to /build/core, which does not exist in the runtime stage and breaks imports.
RUN uv pip install --no-sources /build/core \
    && uv pip install --no-sources /build/linkers \
    && uv pip install --no-sources /build/assembler \
    && uv pip install --no-sources /build/api
# Pre-bake the spaCy model so Presidio's PII redactor doesn't try to pip-install
# at first request (which fails as the non-root brain user can't write to /home/brain).
RUN PIP_DEFAULT_TIMEOUT=300 python -m spacy download en_core_web_sm

FROM base AS runtime
RUN groupadd -r brain && useradd -r -g brain -u 1001 brain
COPY --from=builder /usr/local/lib/python3.11/site-packages /usr/local/lib/python3.11/site-packages
COPY --from=builder /usr/local/bin /usr/local/bin
COPY api /app
COPY tools /app/tools
WORKDIR /app
ENV PYTHONPATH=/app:/app/tools
USER brain
EXPOSE 8080
HEALTHCHECK --interval=10s --timeout=5s --retries=5 \
    CMD curl -sf http://localhost:8080/health || exit 1
CMD ["uvicorn", "brain_api.app:app", "--host", "0.0.0.0", "--port", "8080", \
     "--workers", "2", "--http", "h11", "--proxy-headers", \
     "--access-log", "--log-level", "info"]
