FROM python:3.11-slim AS base
ENV PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1
RUN apt-get update && apt-get install -y --no-install-recommends curl ca-certificates build-essential \
    && rm -rf /var/lib/apt/lists/*

FROM base AS builder
WORKDIR /build
COPY core /build/core
COPY linkers /build/linkers
COPY assembler /build/assembler
RUN pip install /build/core && pip install /build/linkers && pip install /build/assembler

FROM base AS runtime
RUN groupadd -r brain && useradd -r -g brain -u 1001 brain
COPY --from=builder /usr/local/lib/python3.11/site-packages /usr/local/lib/python3.11/site-packages
COPY --from=builder /usr/local/bin /usr/local/bin
COPY assembler /app
WORKDIR /app
USER brain
EXPOSE 8081
HEALTHCHECK --interval=10s --timeout=5s --retries=5 \
    CMD curl -sf http://localhost:8081/health || exit 1
CMD ["uvicorn", "brain_assembler.service:app", "--host", "0.0.0.0", "--port", "8081", \
     "--workers", "2", "--http", "h11"]
