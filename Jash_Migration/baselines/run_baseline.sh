#!/usr/bin/env bash
# run_baseline.sh — Run Project Analysis using the old Claude Agent SDK branch
# and save all artifacts + metadata to baselines/<repo_id>/old_sdk/
#
# Usage (inside backend container or virtualenv):
#   bash Jash_Migration/baselines/run_baseline.sh <project_id> <repo_id_label>
#
# Example:
#   bash Jash_Migration/baselines/run_baseline.sh 42 my-small-repo
#
# Prerequisites:
#   - Docker Compose stack running (or CELERY_BROKER_URL / DB_URL set for direct call)
#   - ANTHROPIC_API_KEY in environment
#   - git checkout origin/local-develop-v2 already done (or pass BRANCH override)
#
# The script triggers a Project Analysis run via the Celery task, waits for completion,
# then copies artifacts from volumes/backend/organization_workspace/<org_id>/
# project_workspace/<project_id>/analysis/ to baselines/<repo_id>/old_sdk/.

set -euo pipefail

PROJECT_ID="${1:?Usage: $0 <project_id> <repo_id_label>}"
REPO_LABEL="${2:?Usage: $0 <project_id> <repo_id_label>}"
BRANCH="${BRANCH:-origin/local-develop-v2}"
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
BASELINES_DIR="$SCRIPT_DIR"
OUTPUT_DIR="$BASELINES_DIR/$REPO_LABEL/old_sdk"

echo "[run_baseline] project_id=$PROJECT_ID repo_label=$REPO_LABEL branch=$BRANCH"
echo "[run_baseline] Output will be saved to: $OUTPUT_DIR"

# --- Step 1: Verify we're on the right branch ---
CURRENT_BRANCH="$(git rev-parse --abbrev-ref HEAD 2>/dev/null || echo unknown)"
if [[ "$CURRENT_BRANCH" != *"local-develop-v2"* ]]; then
    echo "[run_baseline] WARNING: current branch is '$CURRENT_BRANCH', not local-develop-v2."
    echo "  Set BRANCH env or manually checkout before running."
    echo "  Proceeding anyway — ensure the backend is serving from the right branch."
fi

# --- Step 2: Trigger Project Analysis run via Python helper ---
python3 - <<PYEOF
import os, sys, asyncio, json, time

sys.path.insert(0, os.path.join(os.path.dirname("$SCRIPT_DIR"), "..", "backend"))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "app.settings")

# Minimal trigger: call meta_orchestrator_agent directly in-process
# (avoids Celery serialization for baseline runs)
try:
    from project_analysis.meta_orchestrator_agent import run_deterministic_pipeline
except ImportError as e:
    print(f"[run_baseline] Import error: {e}")
    print("  Make sure you are running inside the backend virtualenv or container.")
    sys.exit(1)

project_id = int("$PROJECT_ID")

print(f"[run_baseline] Starting SDK analysis for project_id={project_id} ...")
t0 = time.time()

# Load project data from DB
try:
    import django
    django.setup()
    from project_analysis.tasks.celery_helpers import load_project_for_analysis
    project_data = load_project_for_analysis(project_id)
except Exception as e:
    print(f"[run_baseline] Could not load project from DB: {e}")
    print("  Pass cloned_repos/runtime_configs manually if running outside Django.")
    sys.exit(1)

result = asyncio.run(run_deterministic_pipeline(
    project_id=project_id,
    project_dir=project_data["project_dir"],
    cloned_repos=project_data["cloned_repos"],
    runtime_configs=project_data.get("runtime_configs", []),
    fast_mode=False,  # full mode for baseline
))

elapsed = time.time() - t0
print(f"[run_baseline] Analysis complete in {elapsed:.1f}s")
PYEOF

# --- Step 3: Locate and copy artifacts ---
mkdir -p "$OUTPUT_DIR"

# Find analysis directory (handles multi-org setups)
ANALYSIS_SRC="$(find "$(dirname "$SCRIPT_DIR")/../volumes/backend" \
    -type d -name "analysis" \
    -path "*/project_workspace/$PROJECT_ID/*" 2>/dev/null | head -1)"

if [[ -z "$ANALYSIS_SRC" ]]; then
    echo "[run_baseline] ERROR: Could not find analysis/ directory for project_id=$PROJECT_ID"
    echo "  Check volumes/backend/organization_workspace/*/project_workspace/$PROJECT_ID/analysis/"
    exit 1
fi

echo "[run_baseline] Copying artifacts from: $ANALYSIS_SRC"
cp -v "$ANALYSIS_SRC/architecture.mmd" "$OUTPUT_DIR/" 2>/dev/null || echo "  (architecture.mmd not found)"
cp -v "$ANALYSIS_SRC/threat_model.json" "$OUTPUT_DIR/" 2>/dev/null || echo "  (threat_model.json not found)"
cp -v "$ANALYSIS_SRC/validated_deduplicated_threat_model.json" "$OUTPUT_DIR/" 2>/dev/null || \
    echo "  (validated_deduplicated_threat_model.json not found)"

# --- Step 4: Write run metadata ---
GIT_SHA="$(git rev-parse --short HEAD 2>/dev/null || echo unknown)"
cat > "$OUTPUT_DIR/run_metadata.json" <<EOF
{
  "pipeline_version": "sdk",
  "branch": "$BRANCH",
  "git_sha": "$GIT_SHA",
  "project_id": $PROJECT_ID,
  "repo_label": "$REPO_LABEL",
  "run_timestamp": "$(date -u +%Y-%m-%dT%H:%M:%SZ)",
  "fast_mode": false,
  "notes": "Baseline run from old Claude Agent SDK branch"
}
EOF

echo "[run_baseline] Done. Artifacts saved to: $OUTPUT_DIR"
echo "[run_baseline] Run: python Jash_Migration/baselines/diff_runs.py $OUTPUT_DIR $OUTPUT_DIR  (self-check)"
