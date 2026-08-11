from __future__ import annotations

import json

from project_analysis.Auto.fix_engine import DeterministicFixEngine


def main() -> None:
    finding = {
        "title": "Hardcoded JWT Secret Key",
        "archetype": "runtime_exposure_mismatch",
        "severity": "critical",
        "locations": [{"file": "backend/auth.py", "lines": "12-12"}],
        "evidence": 'SECRET_KEY = "hardcoded"',
        "fix": "Move to environment variable",
    }
    file_path = "backend/auth.py"
    source_code = 'SECRET_KEY = "hardcoded"\n'

    engine = DeterministicFixEngine()
    output = engine.execute(finding_payload=finding, code=source_code, file_path=file_path)
    print(json.dumps(output, indent=2))


if __name__ == "__main__":
    main()
