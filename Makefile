# =============================================================================
# Cognitivtrust Platform — top-level Makefile
#
# Brain-related targets are prefixed `brain-`. Non-brain platform targets can
# be added below. Run `make help` for the full list.
# =============================================================================

SHELL          := /usr/bin/env bash
# Use COMPOSE_FILE from .env (e.g. docker-compose.yml:docker-compose.dev.yml:docker-compose.brain.yml).
# Do not pass -f here — it overrides COMPOSE_FILE. Compose auto-loads .env; brain services
# also mount optional .env.brain via env_file in docker-compose.brain.yml.
COMPOSE        := docker compose
BRAIN_API      := brain-api
NEO4J          := neo4j-brain

.DEFAULT_GOAL := help

.PHONY: help \
	brain-up brain-up-init brain-down brain-restart brain-rebuild brain-build brain-build-restart \
	brain-init brain-ps brain-logs brain-tail \
	demo-all demo-verify \
	brain-seed brain-smoke brain-mcp \
	brain-jwt brain-jwt-refresh brain-shell-api brain-shell-neo4j brain-shell-pg \
	brain-test-unit brain-test-integration brain-test-e2e brain-test-security \
	brain-ingest-tests brain-seed-incidents brain-schedule-tests brain-unschedule-tests

# ---------------------------------------------------------------------------
help:  ## Print this help.
	@awk 'BEGIN {FS = ":.*##"; printf "\nUsage:\n  make \033[36m<target>\033[0m\n\nTargets:\n"} \
		/^[a-zA-Z_-]+:.*?##/ { printf "  \033[36m%-22s\033[0m %s\n", $$1, $$2 }' $(MAKEFILE_LIST)

# ── lifecycle ──────────────────────────────────────────────────────────────
brain-up:  ## Bring the full stack (platform + brain overlay) up.
	$(COMPOSE) up -d

brain-up-init:  ## Bring stack up AND apply schema/topics/migrations (first-time bootstrap).
	$(COMPOSE) up -d
	bash backend/brain/tools/init_stack.sh

brain-init:  ## Apply Neo4j schema + Postgres migrations + create Redpanda topics. Idempotent.
	bash backend/brain/tools/init_stack.sh

brain-down:  ## Stop & remove brain + platform containers (preserves volumes).
	$(COMPOSE) down

brain-restart:  ## Restart all brain services without rebuilding.
	$(COMPOSE) restart $$($(COMPOSE) ps --services | grep '^brain-')

brain-rebuild:  ## Rebuild brain images and restart.
	$(COMPOSE) build $$($(COMPOSE) config --services | grep '^brain-')
	$(COMPOSE) up -d

# Images you touch most often when changing extractors/linkers/stream runner or Brain UI.
# (There is no compose *service* named `brain-linker` — use brain-linker-worker / brain-linker-runtime.)
brain-build:  ## Rebuild stream + linker + extractor + frontend images (no restart).
	$(COMPOSE) build brain-extractor-realtime brain-extractor-stream brain-linker-worker brain-linker-runtime brain-api brain-assembler frontend

# Rebuild then recreate containers so they run the new image (`brain-build` alone does not).
brain-build-restart:  ## After extractor/linker/frontend code changes: build + force-recreate those services.
	$(COMPOSE) build brain-extractor-realtime brain-extractor-stream brain-linker-worker brain-linker-runtime brain-api brain-assembler frontend
	$(COMPOSE) up -d --force-recreate brain-extractor-stream brain-extractor-realtime brain-linker-worker brain-linker-runtime brain-api brain-assembler frontend

# ── observability ──────────────────────────────────────────────────────────
brain-ps:  ## Show status of all brain + dependency containers.
	@$(COMPOSE) ps | grep -E 'NAME|brain-|neo4j-brain|postgres-brain|redpanda|minio|litellm|langfuse'

brain-logs:  ## Tail logs of every brain service.
	$(COMPOSE) logs -f --tail=100 $$($(COMPOSE) ps --services | grep '^brain-')

brain-tail:  ## Tail logs of a single service: make brain-tail SVC=brain-api
	@test -n "$(SVC)" || (echo "Usage: make brain-tail SVC=brain-api"; exit 2)
	$(COMPOSE) logs -f --tail=200 $(SVC)

# ── data + tests ───────────────────────────────────────────────────────────
brain-seed:  ## Emit demo Change chg_8a2f (Kafka) + postgres rows (review queue + connector).
	bash backend/brain/tools/run_in_brain_api.sh sh -c 'cd /app/tools && python seed_demo_change.py && python seed_postgres_demo.py'

brain-smoke:  ## Run init + the full end-to-end smoke (health → CRUD → seed → verify → RBAC).
	bash backend/brain/tools/init_stack.sh
	bash backend/brain/tools/smoke.sh

brain-test-unit:  ## Run brain unit tests inside brain-api.
	bash backend/brain/tools/run_in_brain_api.sh python -m pytest /tests/unit -x -q

brain-test-integration:  ## Run brain integration tests (needs live stack).
	bash backend/brain/tools/run_in_brain_api.sh python -m pytest /tests/integration -x -q

brain-test-e2e:  ## Run brain e2e tests (drives seed + asserts assembled context).
	bash backend/brain/tools/run_in_brain_api.sh python -m pytest /tests/e2e -x -q

brain-test-security:  ## Cross-tenant + PII + audit-chain tests.
	bash backend/brain/tools/run_in_brain_api.sh python -m pytest /tests/security -x -q

# ── demo seeds ──────────────────────────────────────────────────────────────
demo-all:  ## Dry-run the multi-industry demo orchestration.
	python3 backend/demo_seed/orchestrate.py --all --dry-run --secrets-file backend/demo_seed/secrets.demo.example.yaml

demo-verify:  ## Run local/no-token demo verification checks for every industry.
	python3 backend/demo_seed/verify.py --all --secrets-file backend/demo_seed/secrets.demo.example.yaml

# ── utilities ──────────────────────────────────────────────────────────────
brain-jwt:  ## Print a fresh dev JWT for org_id=1 (export JWT=$$(make brain-jwt)).
	@bash backend/brain/tools/print_dev_jwt.sh

brain-mcp:  ## Run brain-mcp once (stdio) — useful for piping MCP JSONRPC.
	$(COMPOSE) --profile mcp run --rm brain-mcp

brain-shell-api:  ## Drop into a shell inside the brain-api container.
	bash backend/brain/tools/run_in_brain_api.sh --tty bash

brain-shell-neo4j:  ## Open cypher-shell against neo4j-brain.
	$(COMPOSE) exec $(NEO4J) cypher-shell -u neo4j -p $${NEO4J_PASSWORD:-brain-neo4j-please-change}

brain-shell-pg:  ## Open psql against postgres-brain.
	@pg_user="$$(docker exec postgres-brain printenv POSTGRES_USER 2>/dev/null || echo brain_user)"; \
	pg_db="$$(docker exec postgres-brain printenv POSTGRES_DB 2>/dev/null || echo brain)"; \
	$(COMPOSE) exec postgres-brain psql -U "$$pg_user" -d "$$pg_db"

# ── IDE-context ingestors ──────────────────────────────────────────────────
# These targets keep the ide_guidance bundle rich. They read from the
# user's ~/work clones and from a hand-curated demo seed, write into
# Neo4j (TestAtom + TEST_COVERS edges; IncidentAtom).

WORK_DIR    ?= $$HOME/work
REPO_PREFIX ?= jimil-ct/
NEO4J_URI   ?= bolt://localhost:7687
# Resolved at recipe-time inside the sub-shell so it works both
# interactively and from a launchd-spawned `make` invocation. We prefer
# an explicit NEO4J_PASSWORD env var if the caller exported one,
# otherwise pull from .env.brain.
brain-ingest-tests:  ## AST-ingest tests under ~/work/* into Brain (TestAtoms + TEST_COVERS).
	@pw="$${NEO4J_PASSWORD:-$$(grep '^NEO4J_PASSWORD=' .env.brain | cut -d= -f2-)}"; \
	python3 scripts/ingest_test_atoms.py \
		--repo-root "$(WORK_DIR)" \
		--repo-prefix "$(REPO_PREFIX)" \
		--neo4j-uri $(NEO4J_URI) \
		--neo4j-pass "$$pw"

brain-seed-incidents:  ## Seed realistic IncidentAtoms covering payment/auth/encryption demo repos.
	@pw="$${NEO4J_PASSWORD:-$$(grep '^NEO4J_PASSWORD=' .env.brain | cut -d= -f2-)}"; \
	python3 scripts/seed_incident_atoms.py \
		--neo4j-uri $(NEO4J_URI) \
		--neo4j-pass "$$pw"

brain-jwt-refresh:  ## Mint a 30d JWT and stamp every Cursor mcp.json / hooks.json (global + per-repo).
	@bash scripts/refresh_cursor_jwt.sh

brain-schedule-tests:  ## Install a launchd agent that re-runs `brain-ingest-tests` hourly.
	@bash scripts/install_test_ingest_schedule.sh install

brain-unschedule-tests:  ## Remove the hourly test-ingest launchd agent.
	@bash scripts/install_test_ingest_schedule.sh uninstall
