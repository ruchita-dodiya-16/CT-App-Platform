"""Promote threat_model findings into validated artifact for project 43 (one-off repair)."""

import json
import os
import sys

os.environ.setdefault("PROJECT_ANALYSIS_ORG_ID", "1")
sys.path.insert(0, "/app")

from project_analysis.meta_orchestrator_agent import (
    _ensure_validated_threat_model_json,
    _load_artifacts_from_analysis_folder,
    _normalize_threat_model_to_findings_format,
)
from project_analysis.workspace import analysis_root

project_id = 43
org_id = 1
artifacts = _load_artifacts_from_analysis_folder(project_id, org_id=org_id)
raw = artifacts.get("threat_model")
threat_model = _normalize_threat_model_to_findings_format(raw) if raw else None
print("threat_model findings:", len((threat_model or {}).get("findings", [])))

_ensure_validated_threat_model_json(project_id, threat_model=threat_model, org_id=org_id)

val_path = analysis_root(project_id, org_id=org_id) / "validated_deduplicated_threat_model.json"
with open(val_path, encoding="utf-8") as f:
    val = json.load(f)
print("validated findings:", len(val.get("findings", [])))
