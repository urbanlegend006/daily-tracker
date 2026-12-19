param(
    [switch]$Reset,
    [switch]$CleanOnly
)

$ErrorActionPreference = "Stop"

$ProjectRoot = Split-Path -Parent $PSScriptRoot
Set-Location $ProjectRoot

$Python = ".\.venv\Scripts\python.exe"

if (-not (Test-Path $Python -PathType Leaf) -or -not (Test-Path ".env")) {
    & "$PSScriptRoot\setup.ps1" -PrepareOnly
    if ($LASTEXITCODE -ne 0) { throw "Environment setup failed." }
}

if ($CleanOnly) {
    Write-Host "Resetting development database to a clean slate..."
    & $Python -m app.cli reset-dev --yes
    if ($LASTEXITCODE -ne 0) { throw "Clean reset failed." }
    Write-Host "Clean database ready. Start the app with .\scripts\run.ps1"
    exit 0
}

if ($Reset) {
    Write-Host "Resetting database before seeding demo data..."
    & $Python -m app.cli reset-dev --yes
    if ($LASTEXITCODE -ne 0) { throw "Database reset failed." }
} else {
    if (Test-Path "data.db") {
        Write-Host "Backing up existing database before seeding..."
        & $Python -m app.cli backup | Out-Null
    }
    & $Python -m app.cli init-db
    if ($LASTEXITCODE -ne 0) { throw "Database initialization failed." }
}

Write-Host "Seeding 5 demo users, 12 projects, and 2 months of activity (manual/automated metrics, entry codes DE-/WT-)..."
& $Python -m app.cli seed-demo
if ($LASTEXITCODE -ne 0) { throw "Demo seeding failed." }

Write-Host ""
Write-Host "Demo seed complete (all users can access active projects; execution types are manual/automated only)."
Write-Host "Start the app with: .\scripts\run.ps1 (or scripts\run.bat)"
Write-Host "To restore a clean slate later, run: .\scripts\seed.ps1 -CleanOnly"
