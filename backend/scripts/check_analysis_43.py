"""Check analysis folder and threat model contents."""

import json
import pathlib

root = pathlib.Path("/organization_workspace/1/project_workspace/43/analysis")
print("Analysis folder contents:")
for f in root.iterdir():
    size = f.stat().st_size if f.is_file() else 0
    print(f"  {f.name} ({size} bytes)")

tm = root / "threat_model.json"
if tm.exists():
    with open(tm) as f:
        d = json.load(f)
    findings = d.get("findings", [])
    print(f"threat_model findings count: {len(findings)}")
    if findings:
        print(f"First finding title: {findings[0].get('title')}")
        print(f"First finding severity: {findings[0].get('severity')}")

val = root / "validated_deduplicated_threat_model.json"
if val.exists():
    with open(val) as f:
        d2 = json.load(f)
    vf = d2.get("findings", d2.get("verified_findings", []))
    print(f"validated findings count: {len(vf)}")
    notes = d2.get("verification_notes", [])
    print(f"verification_notes: {notes[:2]}")
