# Smoke-test MCP Security REST endpoints and (optionally) MCP gateway governance tools.
# Prerequisites:
#   1. Docker Desktop running
#   2. Stack up with dev overlay (exposes :8000 and :7001):
#        docker compose -f docker-compose.yml -f docker-compose.dev.yml up -d --build
#   3. Migrations: docker compose exec backend alembic upgrade head
#   4. .env includes MCP_SECURITY_V1_ENABLED=true (backend + mcp-gateway containers reload on recreate)
#
# Usage:
#   .\scripts\smoke-mcp-security.ps1
#   .\scripts\smoke-mcp-security.ps1 -ApiBase http://localhost:8000 -SkipGateway

param(
    [string] $ApiBase = "http://localhost:8000",
    [string] $GatewayBase = "http://localhost:7001",
    [switch] $SkipGateway
)

$ErrorActionPreference = "Stop"

function Invoke-JsonPost([string] $Uri, [hashtable] $Headers, $Body) {
    return Invoke-RestMethod -Uri $Uri -Method Post -Headers $Headers -Body ($Body | ConvertTo-Json -Depth 20) -ContentType "application/json"
}

$email = "mcp-smoke-$(Get-Random -Maximum 99999)@local.test"
$password = "SmokeTest123!"
$userName = "MCP Smoke"

Write-Host "==> Signup: $email"
Invoke-RestMethod -Uri "$ApiBase/v1/auth/signup" -Method Post -Body (@{
        email     = $email
        password  = $password
        user_name = $userName
    } | ConvertTo-Json) -ContentType "application/json" | Out-Null

Write-Host "==> Login"
$login = Invoke-RestMethod -Uri "$ApiBase/v1/auth/login" -Method Post -Body (@{
        email    = $email
        password = $password
    } | ConvertTo-Json) -ContentType "application/json"
$token = $login.token
if (-not $token) { throw "Login did not return token" }

$auth = @{ Authorization = "Bearer $token" }

Write-Host "==> GET /v1/auth/me"
$me = Invoke-RestMethod -Uri "$ApiBase/v1/auth/me" -Headers $auth
Write-Host ("    user_id={0} org_id={1}" -f $me.user.id, $me.user.org_id)

Write-Host "==> POST /v1/mcp_security/intent"
$intent = Invoke-JsonPost -Uri "$ApiBase/v1/mcp_security/intent" -Headers $auth -Body @{
    task          = "Add a FastAPI route DELETE /appointments/{id} for the current user."
    files_touched = @("routes.py")
    repo_signals  = @{ framework = "fastapi"; auth = "jwt" }
}
$contextId = $intent.context_id
Write-Host ("    context_id={0}" -f $contextId)

Write-Host "==> POST /v1/mcp_security/plan_check"
$plan = Invoke-JsonPost -Uri "$ApiBase/v1/mcp_security/plan_check" -Headers $auth -Body @{
    plan        = "Load appointment by id, delete if found, return 204."
    context_id  = $contextId
}
Write-Host ("    status={0} missing={1}" -f $plan.status, ($plan.missing_controls -join ","))

Write-Host "==> POST /v1/mcp_security/diff_review"
$diff = @"
--- a/routes/appt.py
+++ b/routes/appt.py
@@ -0,0 +1,2 @@
+@router.delete("/{appt_id}")
+async def delete_appt(appt_id: int): ...
"@
$review = Invoke-JsonPost -Uri "$ApiBase/v1/mcp_security/diff_review" -Headers $auth -Body @{
    diff        = $diff
    context_id  = $contextId
}
Write-Host ("    verdict={0}" -f $review.verdict)

Write-Host "==> POST /v1/mcp_security/decisions"
$decision = Invoke-JsonPost -Uri "$ApiBase/v1/mcp_security/decisions" -Headers $auth -Body @{
    decision      = "false_positive"
    category      = "broken_object_auth"
    where         = "routes/appt.py:L1"
    justification = "Smoke test suppression record."
    peril         = @{
        P = 1; E = 1; R = 1; I = 1; L = 1
        total = 5
    }
}
Write-Host ("    record_id={0}" -f $decision.record_id)

Write-Host "OK: All four MCP Security REST endpoints succeeded."

if (-not $SkipGateway) {
    Write-Host "==> Gateway /health"
    try {
        Invoke-RestMethod -Uri "$GatewayBase/health" -TimeoutSec 5 | Out-Null
    } catch {
        Write-Warning "MCP gateway not reachable at $GatewayBase — skip gateway tools. Error: $_"
        exit 0
    }

    Write-Host "==> Gateway tools: check_policy, get_org_rules, report_violation (POST /mcp requires JSON-RPC; use backend directly for quick checks)"
    Write-Host "    Governance proxy: POST $GatewayBase/hook/analyze (optional hook smoke)"
    $hookBody = @{
        event_type = "pre_shell_command"
        payload      = @{ command = "echo smoke" }
    }
    try {
        $hook = Invoke-RestMethod -Uri "$GatewayBase/hook/analyze" -Method Post -Headers $auth -Body ($hookBody | ConvertTo-Json -Depth 10) -ContentType "application/json" -TimeoutSec 30
        Write-Host ("    hook/analyze returned: {0}" -f ($hook | ConvertTo-Json -Compress -Depth 5))
    } catch {
        Write-Warning "hook/analyze failed (CT_FAIL_OPEN / backend policy may affect result): $_"
    }
}
