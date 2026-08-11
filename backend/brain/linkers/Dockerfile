FROM python:3.11-slim AS base
RUN useradd -m -u 1000 brain
WORKDIR /app
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 PIP_DISABLE_PIP_VERSION_CHECK=1

FROM base AS builder
RUN apt-get update -y && apt-get install -y --no-install-recommends gcc build-essential \
 && rm -rf /var/lib/apt/lists/*
COPY core /core
COPY linkers /app
RUN pip install /core && pip install -e /app

FROM base AS runtime
COPY --from=builder /usr/local/lib/python3.11/site-packages /usr/local/lib/python3.11/site-packages
COPY --from=builder /usr/local/bin /usr/local/bin
COPY --from=builder /core /core
COPY --from=builder /app /app
USER brain
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
  CMD python -c "import socket; s=socket.socket(); s.settimeout(2); s.connect(('redpanda', 9092))" || exit 1
CMD ["python", "-m", "linkers.runtime"]
