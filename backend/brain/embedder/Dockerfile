FROM python:3.11-slim AS base
RUN useradd -m -u 1000 brain
WORKDIR /app
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1

FROM base AS builder
COPY embedder /app
RUN pip install -e /app

FROM base AS runtime
COPY --from=builder /usr/local/lib/python3.11/site-packages /usr/local/lib/python3.11/site-packages
COPY --from=builder /usr/local/bin /usr/local/bin
COPY --from=builder /app /app
USER brain
EXPOSE 9100
HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://localhost:9100/health').read()" || exit 1
CMD ["uvicorn", "brain_embedder.app:app", "--host", "0.0.0.0", "--port", "9100", "--workers", "2"]
