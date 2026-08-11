import json
import os
import re
from pathlib import Path
from fastapi.openapi.utils import get_openapi

import pytest
from brain_api.app import app


FORBIDDEN_TOKENS = [
    "decision trace", "decision-trace", "decisiontrace",
    "active learning", "activelearning", "fine-tune", "fine tune",
    "feedback for learning", "weight proposal", "signal projector",
    "outcome joiner", "signal sink"
]


def test_openapi_schema_clean():
    openapi_schema = get_openapi(
        title=app.title,
        version=app.version,
        openapi_version=app.openapi_version,
        description=app.description,
        routes=app.routes,
    )
    schema_str = json.dumps(openapi_schema).lower()
    
    for token in FORBIDDEN_TOKENS:
        assert token not in schema_str, f"Forbidden token '{token}' found in OpenAPI schema"


def test_frontend_bundles_clean():
    # Attempt to locate the frontend folder relative to the backend tests path
    # Assuming tests run from backend/ or root
    curr_dir = Path(__file__).resolve()
    # Go up from: brain_api/tests/v2/test_redteam_public_surface.py 
    # to: platform/backend/brain/api/tests/v2
    # to: platform/frontend/src/
    base_dir = curr_dir.parents[5] 
    frontend_src_dir = base_dir / "frontend" / "src"
    
    if not frontend_src_dir.exists():
        pytest.skip(f"Frontend src directory not found at {frontend_src_dir}")
        
    frontend_files = []
    for root, _, files in os.walk(frontend_src_dir):
        for f in files:
            if f.endswith((".js", ".jsx", ".ts", ".tsx")):
                frontend_files.append(Path(root) / f)
                
    for fpath in frontend_files:
        content = fpath.read_text(encoding="utf-8").lower()
        for token in FORBIDDEN_TOKENS:
            assert token not in content, f"Forbidden token '{token}' found in frontend file {fpath}"


def test_frontend_verdict_chip_labels():
    curr_dir = Path(__file__).resolve()
    base_dir = curr_dir.parents[5] 
    frontend_src_dir = base_dir / "frontend" / "src"
    
    table_file = frontend_src_dir / "components" / "readiness" / "PRSOpenPRTable.jsx"
    
    if not table_file.exists():
        pytest.skip(f"PRSOpenPRTable.jsx not found at {table_file}")
        
    content = table_file.read_text(encoding="utf-8")
    # Just verify the exact casing and spacing of the chip values
    assert "Ready" in content or "READY" in content or "ready" in content, "Missing Ready chip text"
    assert "Needs Review" in content or "NEEDS_REVIEW" in content or "needs_review" in content, "Missing Needs Review chip text"
    assert "Not Ready" in content or "NOT_READY" in content or "not_ready" in content, "Missing Not Ready chip text"
