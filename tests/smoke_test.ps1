$ErrorActionPreference = "Stop"
# Needs a running API, an admin account and the webhook key:
#   $env:ADMIN_EMAIL, $env:ADMIN_PASSWORD  - the account made by `python -m app.cli create-admin`
#   $env:WEBHOOK_API_KEY                   - the same value the API was started with
$base = if ($env:BASE_URL) { $env:BASE_URL } else { "http://127.0.0.1:8000" }
foreach ($name in "ADMIN_EMAIL", "ADMIN_PASSWORD", "WEBHOOK_API_KEY") {
    if (-not [Environment]::GetEnvironmentVariable($name)) { throw "Set the $name environment variable" }
}
$passed = 0
$failed = 0
$errors = @()

function Test-EP {
    param([string]$Name, [scriptblock]$Block)
    try {
        $result = & $Block
        Write-Host "  [PASS] $Name" -ForegroundColor Green
        $script:passed++
        return $result
    }
    catch {
        Write-Host "  [FAIL] $Name - $($_.Exception.Message)" -ForegroundColor Red
        $script:failed++
        $script:errors += "$Name : $($_.Exception.Message)"
        return $null
    }
}

function Test-Err {
    param([string]$Name, [int]$Expected, [scriptblock]$Block)
    try {
        & $Block | Out-Null
        Write-Host "  [FAIL] $Name - expected error but got success" -ForegroundColor Red
        $script:failed++
        $script:errors += "$Name : expected HTTP $Expected but got success"
    }
    catch {
        $status = [int]$_.Exception.Response.StatusCode
        if ($status -eq $Expected) {
            Write-Host "  [PASS] $Name (got $status as expected)" -ForegroundColor Green
            $script:passed++
        }
        else {
            Write-Host "  [FAIL] $Name - expected $Expected got $status" -ForegroundColor Red
            $script:failed++
            $script:errors += "$Name : expected $Expected got $status"
        }
    }
}

Write-Host ""
Write-Host "============================================"
Write-Host " Lead Management System - Smoke Test"
Write-Host "============================================"
Write-Host ""

# 1. Health
Write-Host "1. Health Check"
Test-EP "GET /health" {
    $r = Invoke-RestMethod -Uri "$base/health" -Method GET
    if ($r.status -ne "ok") { throw "status not ok" }
    if ($r.database -ne "ok") { throw "database not ok" }
}

# 2. Auth
Write-Host ""
Write-Host "2. Authentication"
$ts = [DateTimeOffset]::Now.ToUnixTimeMilliseconds()
$testEmail = "smoke${ts}@test.com"

Test-EP "POST /auth/register (asking for admin gives viewer)" {
    $b = @{name="Smoke Tester"; email=$testEmail; password="test1234"; role="admin"} | ConvertTo-Json
    $r = Invoke-RestMethod -Uri "$base/auth/register" -Method POST -Body $b -ContentType "application/json"
    if ($r.role -ne "viewer") { throw "expected viewer, got $($r.role)" }
}

Test-Err "POST /auth/register (duplicate, expect 409)" -Expected 409 {
    $b = @{name="Smoke Tester"; email=$testEmail; password="test1234"} | ConvertTo-Json
    Invoke-RestMethod -Uri "$base/auth/register" -Method POST -Body $b -ContentType "application/json"
}

$token = $null
Test-EP "POST /auth/login" {
    $b = @{email=$testEmail; password="test1234"} | ConvertTo-Json
    $r = Invoke-RestMethod -Uri "$base/auth/login" -Method POST -Body $b -ContentType "application/json"
    if (-not $r.access_token) { throw "no access_token" }
    $script:token = $r.access_token
}

Test-Err "POST /auth/login (wrong pass, expect 400)" -Expected 400 {
    $b = @{email=$testEmail; password="wrongpassword"} | ConvertTo-Json
    Invoke-RestMethod -Uri "$base/auth/login" -Method POST -Body $b -ContentType "application/json"
}

$viewerHeaders = @{Authorization = "Bearer $token"}

Test-Err "viewer cannot create a lead (expect 403)" -Expected 403 {
    $b = @{source="manual"} | ConvertTo-Json
    Invoke-RestMethod -Uri "$base/api/leads" -Method POST -Body $b -ContentType "application/json" -Headers $viewerHeaders
}

$adminToken = $null
Test-EP "POST /auth/login (admin)" {
    $b = @{email=$env:ADMIN_EMAIL; password=$env:ADMIN_PASSWORD} | ConvertTo-Json
    $r = Invoke-RestMethod -Uri "$base/auth/login" -Method POST -Body $b -ContentType "application/json"
    $script:adminToken = $r.access_token
}
$headers = @{Authorization = "Bearer $adminToken"}

Test-Err "GET /api/leads (no auth, expect 401)" -Expected 401 {
    Invoke-RestMethod -Uri "$base/api/leads" -Method GET
}

# 3. Lead CRUD
Write-Host ""
Write-Host "3. Lead CRUD"

$lead = Test-EP "POST /api/leads (create)" {
    $b = @{first_name="Test"; last_name="Lead"; email="lead${ts}@test.com"; phone="+380501111111"; source="scanner"; business_domain="first"; metadata=@{test=$true}} | ConvertTo-Json
    $r = Invoke-RestMethod -Uri "$base/api/leads" -Method POST -Body $b -ContentType "application/json" -Headers $headers
    if ($r.stage -ne "new") { throw "stage should be new, got $($r.stage)" }
    $r
}
$leadId = $lead.id

Test-EP "GET /api/leads/{id}" {
    $r = Invoke-RestMethod -Uri "$base/api/leads/$leadId" -Method GET -Headers $headers
    if ($r.id -ne $leadId) { throw "id mismatch" }
}

Test-EP "GET /api/leads (list)" {
    $r = Invoke-RestMethod -Uri "$base/api/leads?limit=5" -Method GET -Headers $headers
    if ($r.Count -lt 1) { throw "expected at least 1 lead" }
}

$leadNoDomain = Test-EP "POST /api/leads (no domain)" {
    $b = @{first_name="NoDomain"; last_name="Lead"; email="nd${ts}@test.com"; source="manual"} | ConvertTo-Json
    Invoke-RestMethod -Uri "$base/api/leads" -Method POST -Body $b -ContentType "application/json" -Headers $headers
}
$leadNoDomainId = $leadNoDomain.id

# 4. State Machine
Write-Host ""
Write-Host "4. Stage Transitions"

Test-EP "new -> contacted" {
    $b = @{to_stage="contacted"} | ConvertTo-Json
    Invoke-RestMethod -Uri "$base/api/leads/$leadId/stage" -Method PATCH -Body $b -ContentType "application/json" -Headers $headers | Out-Null
}

Test-EP "contacted -> qualified" {
    $b = @{to_stage="qualified"} | ConvertTo-Json
    Invoke-RestMethod -Uri "$base/api/leads/$leadId/stage" -Method PATCH -Body $b -ContentType "application/json" -Headers $headers | Out-Null
}

Test-EP "Verify stage = qualified" {
    $r = Invoke-RestMethod -Uri "$base/api/leads/$leadId" -Method GET -Headers $headers
    if ($r.stage -ne "qualified") { throw "expected qualified, got $($r.stage)" }
}

Test-Err "new -> qualified (skip, expect 400)" -Expected 400 {
    $b = @{to_stage="qualified"} | ConvertTo-Json
    Invoke-RestMethod -Uri "$base/api/leads/$leadNoDomainId/stage" -Method PATCH -Body $b -ContentType "application/json" -Headers $headers
}

Test-EP "new -> lost (always allowed)" {
    $b = @{to_stage="lost"} | ConvertTo-Json
    Invoke-RestMethod -Uri "$base/api/leads/$leadNoDomainId/stage" -Method PATCH -Body $b -ContentType "application/json" -Headers $headers | Out-Null
}

# 5. Activities
Write-Host ""
Write-Host "5. Activities"

Test-EP "Add 6 activities" {
    for ($i = 1; $i -le 6; $i++) {
        $b = @{type="message"; direction="inbound"; text="Msg $i"} | ConvertTo-Json
        Invoke-RestMethod -Uri "$base/api/leads/$leadId/activities" -Method POST -Body $b -ContentType "application/json" -Headers $headers | Out-Null
    }
}

Test-EP "Verify activity_count >= 6" {
    Start-Sleep -Milliseconds 500
    $r = Invoke-RestMethod -Uri "$base/api/leads/$leadId" -Method GET -Headers $headers
    if ($r.activity_count -lt 6) { throw "expected >= 6, got $($r.activity_count)" }
}

# 6. AI Evaluation
Write-Host ""
Write-Host "6. AI Evaluation"

$evalR = Test-EP "POST ai_evaluate" {
    $b = @{sync=$true} | ConvertTo-Json
    $r = Invoke-RestMethod -Uri "$base/api/leads/$leadId/ai_evaluate" -Method POST -Body $b -ContentType "application/json" -Headers $headers
    if (-not $r.score) { throw "no score" }
    $r
}

Test-EP "AI score >= 0.6" {
    $score = [double]("$($evalR.score)" -replace ',', '.')
    if ($score -lt 0.6) { throw "score $score < 0.6" }
}

Test-EP "GET ai_evaluations history" {
    $r = Invoke-RestMethod -Uri "$base/api/leads/$leadId/ai_evaluations" -Method GET -Headers $headers
    if ($r.Count -lt 1) { throw "expected >= 1 evaluation" }
}

# 7. Transfer
Write-Host ""
Write-Host "7. Transfer to Sales"

$sale = Test-EP "POST transfer" {
    $b = @{} | ConvertTo-Json
    $r = Invoke-RestMethod -Uri "$base/api/leads/$leadId/transfer" -Method POST -Body $b -ContentType "application/json" -Headers $headers
    if ($r.lead_stage -ne "transferred") { throw "expected transferred" }
    $r
}

Test-EP "Verify lead stage = transferred" {
    $r = Invoke-RestMethod -Uri "$base/api/leads/$leadId" -Method GET -Headers $headers
    if ($r.stage -ne "transferred") { throw "expected transferred, got $($r.stage)" }
}

Test-Err "duplicate transfer (expect 400)" -Expected 400 {
    $b = @{} | ConvertTo-Json
    Invoke-RestMethod -Uri "$base/api/leads/$leadId/transfer" -Method POST -Body $b -ContentType "application/json" -Headers $headers
}

Test-Err "change transferred lead (expect 403)" -Expected 403 {
    $b = @{to_stage="lost"} | ConvertTo-Json
    Invoke-RestMethod -Uri "$base/api/leads/$leadId/stage" -Method PATCH -Body $b -ContentType "application/json" -Headers $headers
}

# 8. Sales
Write-Host ""
Write-Host "8. Sales"

Test-EP "GET /api/sales (list)" {
    $r = Invoke-RestMethod -Uri "$base/api/sales" -Method GET -Headers $headers
    if ($r.Count -lt 1) { throw "expected >= 1 sale" }
}

Test-EP "GET /api/sales/{id}" {
    Invoke-RestMethod -Uri "$base/api/sales/$($sale.sale_id)" -Method GET -Headers $headers | Out-Null
}

# 9. Admin
Write-Host ""
Write-Host "9. Admin"

Test-EP "GET /api/admin/ai/status" {
    $r = Invoke-RestMethod -Uri "$base/api/admin/ai/status" -Method GET -Headers $headers
    if ($null -eq $r.total_evaluations) { throw "no total_evaluations" }
}

# 10. Webhooks
Write-Host ""
Write-Host "10. Webhooks"

Test-Err "webhook without API key (expect 401)" -Expected 401 {
    $b = @{source="partner"} | ConvertTo-Json
    Invoke-RestMethod -Uri "$base/api/webhooks/lead_created" -Method POST -Body $b -ContentType "application/json"
}

Test-EP "POST /api/webhooks/lead_created" {
    $newts = [DateTimeOffset]::Now.ToUnixTimeMilliseconds()
    $b = @{first_name="Webhook"; last_name="Lead"; email="wh${newts}@test.com"; source="partner"; business_domain="second"} | ConvertTo-Json
    Invoke-RestMethod -Uri "$base/api/webhooks/lead_created" -Method POST -Body $b -ContentType "application/json" -Headers @{"X-API-Key" = $env:WEBHOOK_API_KEY} | Out-Null
}

# Summary
Write-Host ""
Write-Host "============================================"
if ($failed -eq 0) {
    Write-Host " ALL $passed TESTS PASSED" -ForegroundColor Green
}
else {
    Write-Host " RESULTS: $passed passed, $failed failed" -ForegroundColor Red
}
Write-Host "============================================"

if ($errors.Count -gt 0) {
    Write-Host ""
    Write-Host "Failures:" -ForegroundColor Red
    foreach ($e in $errors) {
        Write-Host "  - $e" -ForegroundColor Red
    }
}

exit $failed
