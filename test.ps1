<#
.SYNOPSIS
    Run the complete automated test suite: backend (pytest) and frontend (vitest + typecheck).
#>
$ErrorActionPreference = 'Stop'
Set-Location $PSScriptRoot
$failed = $false

Write-Host "`n== Backend (pytest) ==" -ForegroundColor White
& uv run python -m pytest -q
if ($LASTEXITCODE -ne 0) { $failed = $true }

Write-Host "`n== Frontend (typecheck + vitest) ==" -ForegroundColor White
Push-Location frontend
if (-not (Test-Path node_modules)) { & npm ci --no-fund --no-audit --loglevel=error }
& npx tsc --noEmit
if ($LASTEXITCODE -ne 0) { $failed = $true }
& npx vitest run
if ($LASTEXITCODE -ne 0) { $failed = $true }
Pop-Location

if ($failed) {
    Write-Host "`nSome tests FAILED." -ForegroundColor Red
    exit 1
}
Write-Host "`nAll tests passed." -ForegroundColor Green
