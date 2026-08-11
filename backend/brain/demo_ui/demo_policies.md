# Context Brain Demo Policies

Create these policies through the platform API or Governance UI before the demo.
They are real platform policies and should be mirrored to Context Brain as `PolicyAtom`
records through the governance event pipeline.

Set:

```bash
export PLATFORM_API_URL=https://localhost/api
export PLATFORM_JWT='<platform bearer token>'
```

## 1. Encryption Key Rotation

```bash
curl -k -X POST "$PLATFORM_API_URL/v1/governance/policies" \
  -H "Authorization: Bearer $PLATFORM_JWT" \
  -H "Content-Type: application/json" \
  -d '{
    "name": "Encryption Key Rotation",
    "description": "Security-sensitive encryption changes must include key identifiers, rotation windows, and integrity verification.",
    "mode": "enforce",
    "priority": 100,
    "is_active": true,
    "rules": [
      {
        "target": "file_path",
        "pattern": "src/enote/.*(encryptor|key_manager).*\\.py",
        "severity": "high",
        "message": "Encryption changes require key rotation metadata and integrity verification."
      }
    ]
  }'
```

## 2. Human Review Required for Security Changes

```bash
curl -k -X POST "$PLATFORM_API_URL/v1/governance/policies" \
  -H "Authorization: Bearer $PLATFORM_JWT" \
  -H "Content-Type: application/json" \
  -d '{
    "name": "Human Review Required for Security Changes",
    "description": "Security-sensitive signing and encryption changes require explicit human review before merge.",
    "mode": "enforce",
    "priority": 90,
    "is_active": true,
    "rules": [
      {
        "target": "file_path",
        "pattern": "src/(security/signing|enote/.*)\\.py",
        "severity": "high",
        "message": "Security-sensitive changes require human review evidence."
      }
    ]
  }'
```

## 3. Audit Trail for Sensitive Operations

```bash
curl -k -X POST "$PLATFORM_API_URL/v1/governance/policies" \
  -H "Authorization: Bearer $PLATFORM_JWT" \
  -H "Content-Type: application/json" \
  -d '{
    "name": "Audit Trail for Sensitive Operations",
    "description": "Encryption operations should produce audit records with actor, request, document, and key metadata.",
    "mode": "monitor",
    "priority": 80,
    "is_active": true,
    "rules": [
      {
        "target": "file_path",
        "pattern": "src/enote/(audit|rate_limiter)\\.py",
        "severity": "medium",
        "message": "Sensitive encryption operations should include audit and abuse-prevention controls."
      }
    ]
  }'
```

## Demo Verification

After creating policies, open the Streamlit **Graph Explorer** and filter by `policy`.
You should see the policy atoms after the governance extractor processes `raw.governance`.
