$ErrorActionPreference = "Stop"

$ProjectRoot = Split-Path -Parent $PSScriptRoot
Set-Location $ProjectRoot

$Python = ".\.venv\Scripts\python.exe"
if (-not (Test-Path $Python -PathType Leaf)) {
    & "$PSScriptRoot\setup.ps1"
} else {
    & $Python -m app.cli check-db
    if ($LASTEXITCODE -eq 2) {
        & "$PSScriptRoot\setup.ps1" -DatabaseOnly
    } elseif ($LASTEXITCODE -ne 0) {
        throw "The database readiness check failed. See the error above."
    }
}

& $Python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
if ($LASTEXITCODE -ne 0) { throw "Uvicorn failed to start or exited with an error." }