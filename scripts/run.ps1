$ErrorActionPreference = "Stop"

$ProjectRoot = Split-Path -Parent $PSScriptRoot
Set-Location $ProjectRoot

$Python = ".\.venv\Scripts\python.exe"

function Invoke-TrackerPython {
    param([Parameter(Mandatory)][string[]]$Arguments)

    $PreviousErrorActionPreference = $ErrorActionPreference
    $ErrorActionPreference = "Continue"
    try {
        $Output = (& $Python @Arguments 2>&1 | Out-String).Trim()
        $ExitCode = $LASTEXITCODE
    } finally {
        $ErrorActionPreference = $PreviousErrorActionPreference
    }
    [pscustomobject]@{ Output = $Output; ExitCode = $ExitCode }
}

$PythonReady = $false
if (Test-Path $Python -PathType Leaf) {
    $VersionCheck = Invoke-TrackerPython @("--version")
    $PythonReady = $VersionCheck.ExitCode -eq 0
}
if (-not $PythonReady) {
    & "$PSScriptRoot\setup.ps1" -PrepareOnly
    if ($LASTEXITCODE -ne 0) { throw "Python environment setup failed." }
}
if (-not (Test-Path ".env")) {
    Copy-Item ".env.example" ".env"
    Write-Host "Created .env from .env.example. Review its secret and configuration settings."
}

$ReadinessCheck = Invoke-TrackerPython @("-m", "app.cli", "check-db")
if ($ReadinessCheck.Output) { Write-Output $ReadinessCheck.Output }
if ($ReadinessCheck.ExitCode -eq 2) {
    & "$PSScriptRoot\setup.ps1" -DatabaseOnly
    if ($LASTEXITCODE -ne 0) { throw "Database initialization failed. See the error above." }
} elseif ($ReadinessCheck.ExitCode -ne 0) {
    throw "The database readiness check failed. See the error above."
}

$BindCheck = Invoke-TrackerPython @("-m", "app.cli", "server-bind")
if ($BindCheck.ExitCode -ne 0) { throw "Could not read the configured app address." }
$ServerBind = $BindCheck.Output | ConvertFrom-Json
$PreviousErrorActionPreference = $ErrorActionPreference
$ErrorActionPreference = "Continue"
try {
    & $Python -m uvicorn app.main:app --host $ServerBind.host --port $ServerBind.port --no-proxy-headers
    $UvicornExitCode = $LASTEXITCODE
} finally {
    $ErrorActionPreference = $PreviousErrorActionPreference
}
if ($UvicornExitCode -ne 0) { throw "Uvicorn failed to start or exited with an error." }
