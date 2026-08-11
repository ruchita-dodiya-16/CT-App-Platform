# Pin Bookworm — `python:3.12-slim` may track Debian testing (trixie), where apt/sqv verification often fails in CI/builds.
FROM python:3.12-slim-bookworm

WORKDIR /app

COPY requirements.txt .

RUN apt-get update && apt-get install -y --no-install-recommends \
  git \
  curl \
  ca-certificates \
  gcc \
  python3-dev \
  && curl -fsSL https://deb.nodesource.com/setup_20.x | bash - \
  && apt-get install -y nodejs \
  && rm -rf /var/lib/apt/lists/*

RUN pip install --no-cache-dir --upgrade pip \
  && pip install --no-cache-dir -r requirements.txt

# Security scanners for AutoFix ingest pipeline
RUN curl -sfL https://raw.githubusercontent.com/aquasecurity/trivy/main/contrib/install.sh \
      | sh -s -- -b /usr/local/bin \
  && curl -sSfL https://raw.githubusercontent.com/anchore/grype/main/install.sh \
      | sh -s -- -b /usr/local/bin \
  && curl -sSfL https://github.com/google/osv-scanner/releases/latest/download/osv-scanner_linux_amd64 \
      -o /usr/local/bin/osv-scanner \
  && chmod +x /usr/local/bin/osv-scanner \
  && pip install --no-cache-dir semgrep

# Install Claude Code CLI before copying source so this layer is cached
# and not re-downloaded on every code change.
RUN npm install -g @anthropic-ai/claude-code

COPY . .

# The canonical LLM profiles config lives at config/llm_profiles.yaml in the repo
# root (outside this build context). In docker-compose the file is bind-mounted at
# runtime: ./config/llm_profiles.yaml:/app/config/llm_profiles.yaml:ro
# For standalone builds (no compose), create an empty placeholder so the image builds;
# the application falls back gracefully and startup validation logs a warning.
RUN mkdir -p /app/config && \
    if [ ! -f /app/config/llm_profiles.yaml ]; then \
      printf 'profiles: {}\n' > /app/config/llm_profiles.yaml; \
      echo "INFO: /app/config/llm_profiles.yaml not present in build context — placeholder created."; \
      echo "      Mount the canonical config/llm_profiles.yaml at runtime via docker-compose volume."; \
    fi

ENV PYTHONPATH=/app:/app/ai_engine
ENV LLM_PROFILES_PATH=/app/config/llm_profiles.yaml
ENV LLM_PROFILE_ID=default

EXPOSE 8000

HEALTHCHECK --interval=10s --timeout=5s --retries=5 --start-period=30s \
  CMD curl -f http://localhost:8000/health || exit 1

# WEB_CONCURRENCY env var overrides the default of 2 workers.
# Keep-alive timeout matches the 900-second upstream proxy timeout.
CMD ["sh", "-c", "exec uvicorn api.app:app --host 0.0.0.0 --port 8000 --workers ${WEB_CONCURRENCY:-2} --timeout-keep-alive 900"]
