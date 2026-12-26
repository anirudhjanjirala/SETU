<#
.SYNOPSIS
  Windows PowerShell helper for checking dependencies and starting local Voice Agent / SaaS profiles.
  Does NOT migrate persistent databases or hardcode admin passwords.
#>
param(
  [ValidateSet("check", "local", "postgres", "worker")]
  [string]$Mode = "check"
)

$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
Set-Location $Root

$Py = Join-Path $Root ".venv\Scripts\python.exe"
if (-not (Test-Path $Py)) { throw "Virtual environment not found at $Py" }

Write-Host "=== Environment Readiness ===" -ForegroundColor Cyan
& $Py --version
& (Join-Path $Root ".venv\Scripts\alembic.exe") heads
if (Get-Command docker -ErrorAction SilentlyContinue) {
  Write-Host "Docker available: $(docker --version)"
} else {
  Write-Host "Docker not found (optional for local mode)." -ForegroundColor Yellow
}

if ($Mode -eq "check") {
  Write-Host "Readiness check finished. Use -Mode local | postgres | worker to start." -ForegroundColor Green
  exit 0
}

if ($Mode -eq "local") {
  $env:DATABASE_MODE = "local"
  $env:APP_ENV = "development"
  Write-Host "Starting local Neha experience on http://127.0.0.1:8000 ..." -ForegroundColor Green
  & $Py -m uvicorn server.main:app --host 127.0.0.1 --port 8000
}
elseif ($Mode -eq "postgres") {
  if (-not $env:DATABASE_URL) { throw "Set DATABASE_URL before running -Mode postgres." }
  $env:DATABASE_MODE = "postgres"
  Write-Host "Starting PostgreSQL SaaS server on http://127.0.0.1:8000 ..." -ForegroundColor Green
  & $Py -m uvicorn server.main:app --host 127.0.0.1 --port 8000
}
elseif ($Mode -eq "worker") {
  if (-not $env:DATABASE_URL -or -not $env:WORKFLOW_WORKER_WORKSPACE_ID) {
    throw "Set DATABASE_URL and WORKFLOW_WORKER_WORKSPACE_ID before running -Mode worker."
  }
  Write-Host "Starting background workflow worker..." -ForegroundColor Green
  & $Py -m server.workflow_worker
}
