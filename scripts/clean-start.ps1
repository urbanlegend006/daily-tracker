param(
    [switch]$Force,
    [switch]$NoBackup
)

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

function Get-ConfiguredBind {
    $BindCheck = Invoke-TrackerPython @("-m", "app.cli", "server-bind")
    if ($BindCheck.ExitCode -ne 0) {
        throw "Could not read the configured app address.`n$($BindCheck.Output)"
    }
    return $BindCheck.Output | ConvertFrom-Json
}

function Stop-ProjectServer {
    $Bind = Get-ConfiguredBind
    $Port = [int]$Bind.port

    if (-not (Get-Command Get-NetTCPConnection -ErrorAction SilentlyContinue)) {
        Write-Host "Get-NetTCPConnection is unavailable; make sure the app is stopped before continuing."
        return
    }

    $connections = @(Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue)
    $processIds = @($connections | Select-Object -ExpandProperty OwningProcess -Unique)
    foreach ($processId in $processIds) {
        $process = Get-CimInstance Win32_Process -Filter "ProcessId = $processId" -ErrorAction SilentlyContinue
        $commandLine = if ($process) { [string]$process.CommandLine } else { "" }
        if ($commandLine -match "uvicorn" -or $commandLine -match "app\.main:app") {
            Write-Host "Stopping the running app on port $Port (PID $processId)..."
            Stop-Process -Id $processId -Force
        } else {
            $details = if ($process) { $process.Name } else { "unknown process" }
            throw "Port $Port is in use by $details (PID $processId), not this app. Stop it manually and try again."
        }
    }

    $deadline = (Get-Date).AddSeconds(10)
    while ((Get-Date) -lt $deadline) {
        $stillListening = @(Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue)
        if ($stillListening.Count -eq 0) { return }
        Start-Sleep -Milliseconds 200
    }
    throw "Port $Port is still in use after stopping the app. Stop it manually and try again."
}

if (-not (Test-Path $Python -PathType Leaf)) {
    & "$PSScriptRoot\setup.ps1" -PrepareOnly
    if ($LASTEXITCODE -ne 0) { throw "Python environment setup failed." }
}

if (-not $Force) {
    Write-Host "This will delete the current development database and recreate it with only:"
    Write-Host "  - system defaults (roles, permissions, lookups, settings, default team)"
    Write-Host "  - the development administrator account admin/admin"
    Write-Host ""
    $answer = Read-Host "Type YES to continue"
    if ($answer -ne "YES") {
        Write-Host "Cancelled."
        exit 1
    }
}

Stop-ProjectServer

if (-not $NoBackup -and (Test-Path "data.db")) {
    Write-Host "Backing up the current database before resetting..."
    $Backup = Invoke-TrackerPython @("-m", "app.cli", "backup")
    if ($Backup.Output) { Write-Output $Backup.Output }
    if ($Backup.ExitCode -ne 0) {
        throw "Database backup failed. Re-run with -NoBackup to skip the backup."
    }
}

Write-Host "Recreating a clean development database..."
& "$PSScriptRoot\seed.ps1" -CleanOnly
if ($LASTEXITCODE -ne 0) { throw "Clean database reset failed." }

Write-Host "Ensuring the development administrator account exists..."
& $Python -m app.cli seed-dev-admin
if ($LASTEXITCODE -ne 0) { throw "Development administrator setup failed." }

Write-Host ""
Write-Host "Clean database ready. Sign in as admin / admin and change the password at first sign-in."
& "$PSScriptRoot\run.ps1"
if ($LASTEXITCODE -ne 0) { throw "The app exited with an error." }
