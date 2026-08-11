#!/usr/bin/env bash
# run_migrated.sh — Run Project Analysis using the migrated LangGraph pipeline
# and save all artifacts + metadata to baselines/<repo_id>/migrated/
#
# Usage (inside backend container or virtualenv):
#   bash Jash_Migration/baselines/run_migrated.sh <project_id> <repo_id_label>
#
# Example:
#   bash Jash_Migration/baselines/run_migrated.sh 42 my-small-repo
#
# Set PROJECT_ANALYSIS_PARITY_MODE=1 (and other parity flags) before running
# to activate parity profile. Without them, the current production config is used.

set -euo pipefail

PROJECT_ID="${1:?Usage: $0 <project_id> <repo_id_label>}"
REPO_LABEL="${2:?Usage: $0 <project_id> <repo_id_label>}"
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
BASELINES_DIR="$SCRIPT_DIR"
OUTPUT_DIR="$BASELINES_DIR/$REPO_LABEL/migrated"

# Parity flag summary for metadata
PARITY_MODE="${PROJECT_ANALYSIS_PARITY_MODE:-0}"
SUBAGENT_CTX="${SUBAGENT_INHERIT_PARENT_CONTEXT:-false}"
MANIFEST_LLM="${MANIFEST_SEMANTIC_LLM:-off}"
FP_MEM="${FP_MEMORY_ENABLED:-off}"
PHASE3="${THREAT_MODELER_PHASE_3:-auto}"
FINDINGS_CAP="${MAX_FINDINGS_PARITY_OVERRIDE:-1000}"

echo "[run_migrated] project_id=$PROJECT_ID repo_label=$REPO_LABEL"
echo "[run_migrated] Parity flags: PARITY_MODE=$PARITY_MODE SUBAGENT_CTX=$SUBAGENT_CTX MANIFEST_LLM=$MANIFEST_LLM FP_MEM=$FP_MEM PHASE3=$PHASE3 FINDINGS_CAP=$FINDINGS_CAP"
echo "[run_migrated] Output will be saved to: $OUTPUT_DIR"

# --- Step 1: Trigger migrated pipeline ---
python3 - <<PYEOF
import os, sys, asyncio, json, time

sys.path.insert(0, os.path.join(os.path.dirname("$SCRIPT_DIR"), "..", "backend"))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "app.settings")

try:
    from project_analysis.meta_orchestrator_agent import _run_deterministic_pipeline_async
except ImportError as e:
    print(f"[run_migrated] Import error: {e}")
    sys.exit(1)

project_id = int("$PROJECT_ID")

print(f"[run_migrated] Starting migrated analysis for project_id={project_id} ...")
t0 = time.time()

try:
    import django
    django.setup()
    from project_analysis.tasks.celery_helpers import load_project_for_analysis
    project_data = load_project_for_analysis(project_id)
except Exception as e:
    print(f"[run_migrated] Could not load project from DB: {e}")
    sys.exit(1)

result = asyncio.run(_run_deterministic_pipeline_async(
    project_id=project_id,
    project_dir=project_data["project_dir"],
    cloned_repos=project_data["cloned_repos"],
    runtime_configs=project_data.get("runtime_configs", []),
    fast_mode=False,  # full mode for comparison
))

elapsed = time.time() - t0
print(f"[run_migrated] Analysis complete in {elapsed:.1f}s")
PYEOF

# --- Step 2: Locate and copy artifacts ---
mkdir -p "$OUTPUT_DIR"

ANALYSIS_SRC="$(find "$(dirname "$SCRIPT_DIR")/../volumes/backend" \
    -type d -name "analysis" \
    -path "*/project_workspace/$PROJECT_ID/*" 2>/dev/null | head -1)"

if [[ -z "$ANALYSIS_SRC" ]]; then
    echo "[run_migrated] ERROR: Could not find analysis/ directory for project_id=$PROJECT_ID"
    exit 1
fi

echo "[run_migrated] Copying artifacts from: $ANALYSIS_SRC"
cp -v "$ANALYSIS_SRC/architecture.mmd" "$OUTPUT_DIR/" 2>/dev/null || echo "  (architecture.mmd not found)"
cp -v "$ANALYSIS_SRC/threat_model.json" "$OUTPUT_DIR/" 2>/dev/null || echo "  (threat_model.json not found)"
cp -v "$ANALYSIS_SRC/validated_deduplicated_threat_model.json" "$OUTPUT_DIR/" 2>/dev/null || \
    echo "  (validated_deduplicated_threat_model.json not found)"

# --- Step 3: Write run metadata ---
GIT_SHA="$(git rev-parse --short HEAD 2>/dev/null || echo unknown)"
cat > "$OUTPUT_DIR/run_metadata.json" <<EOF
{
  "pipeline_version": "migrated",
  "git_sha": "$GIT_SHA",
  "project_id": $PROJECT_ID,
  "repo_label": "$REPO_LABEL",
  "run_timestamp": "$(date -u +%Y-%m-%dT%H:%M:%SZ)",
  "fast_mode": false,
  "parity_flags": {
    "PROJECT_ANALYSIS_PARITY_MODE": "$PARITY_MODE",
    "SUBAGENT_INHERIT_PARENT_CONTEXT": "$SUBAGENT_CTX",
    "MANIFEST_SEMANTIC_LLM": "$MANIFEST_LLM",
    "FP_MEMORY_ENABLED": "$FP_MEM",
    "THREAT_MODELER_PHASE_3": "$PHASE3",
    "MAX_FINDINGS_PARITY_OVERRIDE": "$FINDINGS_CAP"
  }
}
EOF

echo "[run_migrated] Done. Artifacts saved to: $OUTPUT_DIR"
echo "[run_migrated] Run: python Jash_Migration/baselines/diff_runs.py $BASELINES_DIR/$REPO_LABEL/old_sdk $OUTPUT_DIR"
