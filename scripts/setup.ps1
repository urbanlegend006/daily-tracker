param([switch]$DatabaseOnly, [switch]$PrepareOnly)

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

$VenvUsable = $false
if (Test-Path $Python -PathType Leaf) {
    $VersionCheck = Invoke-TrackerPython @("--version")
    $VenvUsable = $VersionCheck.ExitCode -eq 0
    if (-not $VenvUsable) {
        $StaleVenv = ".venv-stale-$(Get-Date -Format 'yyyyMMdd-HHmmss')"
        Move-Item -LiteralPath ".\.venv" -Destination $StaleVenv
        Write-Host "The existing virtual environment was unusable and has been kept at $StaleVenv. Recreating it."
    }
} else {
    $VenvUsable = $false
}
if (-not $VenvUsable) {
    if (-not (Get-Command python -ErrorAction SilentlyContinue)) {
        throw "Python 3.12 or 3.13 is required for the pinned project dependencies."
    }

    $PythonVersion = & python -c "import sys; print(f'{sys.version_info.major}.{sys.version_info.minor}')"
    if ($LASTEXITCODE -ne 0) { throw "Could not check the Python version." }
    if ([version]$PythonVersion -lt [version]"3.12") {
        throw "Python 3.12 or 3.13 is required for the pinned project dependencies; found $PythonVersion."
    }

    $BootstrapPython = "python"
    $BootstrapArguments = @()
    if ([version]$PythonVersion -ge [version]"3.14") {
        $InstalledPythonVersions = @()
        if (Get-Command py -ErrorAction SilentlyContinue) {
            $LauncherList = (& py -0p | Out-String)
            if ($LASTEXITCODE -eq 0) {
                if ($LauncherList -match '(?m)^\s*-V:3\.13\s') { $InstalledPythonVersions += "3.13" }
                if ($LauncherList -match '(?m)^\s*-V:3\.12\s') { $InstalledPythonVersions += "3.12" }
            }
        }
        if ($InstalledPythonVersions.Count -eq 0) {
            throw "The pinned dependencies require Python 3.12 or 3.13. Python $PythonVersion is installed, but the Python launcher found no supported runtime."
        }
        $SelectedVersion = $InstalledPythonVersions[0]
        $BootstrapPython = "py"
        $BootstrapArguments = @("-$SelectedVersion")
        Write-Host "Using Python $SelectedVersion for the pinned dependencies."
    }

    & $BootstrapPython @BootstrapArguments -m venv .venv
    if ($LASTEXITCODE -ne 0) { throw "Virtual environment creation failed." }
    $VenvUsable = $true
    $DatabaseOnly = $false
}

if (-not $DatabaseOnly) {
    $UvCmd = Get-Command uv -ErrorAction SilentlyContinue
    if ($UvCmd) {
        Write-Host "Installing dependencies with uv..."
        $InstallOut = & uv pip install --python ".venv\Scripts\python.exe" -r requirements.txt 2>&1
        $InstallExit = $LASTEXITCODE
        if ($InstallOut) { Write-Output $InstallOut }
        if ($InstallExit -ne 0) { throw "Dependency installation failed." }
    } else {
        $InstallResult = Invoke-TrackerPython @("-m", "pip", "install", "-r", "requirements.txt")
        if ($InstallResult.Output) { Write-Output $InstallResult.Output }
        if ($InstallResult.ExitCode -ne 0) { throw "Dependency installation failed." }
    }
}
if (-not (Test-Path ".env")) {
    Copy-Item ".env.example" ".env"
    Write-Host "Created .env. Set a unique SESSION_SECRET and administrator settings before network deployment."
}

if ($PrepareOnly) {
    Write-Host "Dependencies and .env are ready. Run .\scripts\run.ps1."
    exit 0
}

$MigrationResult = Invoke-TrackerPython @("-m", "app.cli", "init-db")
if ($MigrationResult.Output) { Write-Output $MigrationResult.Output }
if ($MigrationResult.ExitCode -ne 0) { throw "Database migration failed." }
$ReadinessResult = Invoke-TrackerPython @("-m", "app.cli", "check-db")
if ($ReadinessResult.Output) { Write-Output $ReadinessResult.Output }
if ($ReadinessResult.ExitCode -eq 2) {
    $SeedResult = Invoke-TrackerPython @("-m", "app.cli", "seed")
    if ($SeedResult.Output) { Write-Output $SeedResult.Output }
    if ($SeedResult.ExitCode -ne 0) { throw "Database seeding failed." }
} elseif ($ReadinessResult.ExitCode -ne 0) {
    throw "The database readiness check failed. See the error above."
}
$FinalReadinessResult = Invoke-TrackerPython @("-m", "app.cli", "check-db")
if ($FinalReadinessResult.Output) { Write-Output $FinalReadinessResult.Output }
if ($FinalReadinessResult.ExitCode -ne 0) { throw "The database is not ready after setup." }
Write-Host "Setup complete. Start locally with: .\scripts\run.ps1"
