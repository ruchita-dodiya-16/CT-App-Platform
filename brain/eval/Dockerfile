FROM python:3.11-slim AS base
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1
RUN useradd -ms /bin/bash brain
WORKDIR /app

COPY eval/pyproject.toml /app/eval/pyproject.toml
COPY core /app/core
RUN pip install -e /app/core && pip install -e /app/eval

COPY eval /app/eval
ENV PYTHONPATH=/app/eval:/app/core

USER brain
ENTRYPOINT ["python", "-m"]
CMD ["brain_eval.runners.retrieval_eval"]
