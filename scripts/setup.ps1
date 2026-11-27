param([switch]$DatabaseOnly)

$ErrorActionPreference = "Stop"

$ProjectRoot = Split-Path -Parent $PSScriptRoot
Set-Location $ProjectRoot

$Python = ".\.venv\Scripts\python.exe"
if (-not (Test-Path $Python -PathType Leaf)) {
    if (-not (Get-Command python -ErrorAction SilentlyContinue)) {
        throw "Python 3.12 or newer is required."
    }

    $PythonVersion = & python -c "import sys; print(f'{sys.version_info.major}.{sys.version_info.minor}')"
    if ($LASTEXITCODE -ne 0) { throw "Could not check the Python version." }
    if ([version]$PythonVersion -lt [version]"3.12") {
        throw "Python 3.12 or newer is required; found $PythonVersion."
    }

    & python -m venv .venv
    if ($LASTEXITCODE -ne 0) { throw "Virtual environment creation failed." }
    $DatabaseOnly = $false
}

if (-not $DatabaseOnly) {
    & $Python -m pip install -r requirements.txt
    if ($LASTEXITCODE -ne 0) { throw "Dependency installation failed." }
}
if (-not (Test-Path ".env")) {
    Copy-Item ".env.example" ".env"
    Write-Host "Created .env. Set a unique SESSION_SECRET and administrator settings before network deployment."
}

& $Python -m app.cli init-db
if ($LASTEXITCODE -ne 0) { throw "Database migration failed." }
& $Python -m app.cli check-db
if ($LASTEXITCODE -eq 2) {
    & $Python -m app.cli seed
    if ($LASTEXITCODE -ne 0) { throw "Database seeding failed." }
} elseif ($LASTEXITCODE -ne 0) {
    throw "The database readiness check failed. See the error above."
}
& $Python -m app.cli check-db
if ($LASTEXITCODE -ne 0) { throw "The database is not ready after setup." }
Write-Host "Setup complete. Start locally with: .\scripts\run.ps1"
