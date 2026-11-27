param(
    [string]$MySqlServiceName = "MySQL84",
    [ValidateRange(5, 300)]
    [int]$MySqlStartTimeoutSeconds = 30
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
    Write-Host "Created .env from .env.example. Review its MySQL connection and secret settings."
}

# Install newly added database drivers when upgrading an existing virtual environment.
$DriverReady = $false
$DriverCheck = Invoke-TrackerPython @("-c", "import pymysql")
$DriverReady = $DriverCheck.ExitCode -eq 0
if (-not $DriverReady) {
    & "$PSScriptRoot\setup.ps1" -PrepareOnly
    if ($LASTEXITCODE -ne 0) { throw "Dependency setup failed." }
}

$DialectCheck = Invoke-TrackerPython @("-m", "app.cli", "database-dialect")
if ($DialectCheck.ExitCode -ne 0) { throw "Could not read the configured database settings. Check .env." }
$Dialect = $DialectCheck.Output

if ($Dialect -eq "mysql") {
    try {
        $Service = Get-Service -Name $MySqlServiceName -ErrorAction Stop
    } catch {
        throw "MySQL Windows service '$MySqlServiceName' was not found. Install MySQL Community Server 8.4 as a Windows service, or pass -MySqlServiceName with the installed service name."
    }

    if ($Service.Status -ne "Running") {
        Write-Host "Starting MySQL service '$MySqlServiceName'..."
        try {
            Start-Service -Name $MySqlServiceName -ErrorAction Stop
        } catch {
            throw "Could not start MySQL service '$MySqlServiceName'. Starting a Windows service may require an elevated PowerShell window. Start it from Services or run Start-Service -Name '$MySqlServiceName' as an administrator, then run this script again."
        }
    }

    $Deadline = [DateTime]::UtcNow.AddSeconds($MySqlStartTimeoutSeconds)
    $Connected = $false
    $ConnectionMessage = "MySQL did not become ready before the timeout."
    do {
        $Service = Get-Service -Name $MySqlServiceName
        if ($Service.Status -eq "Running") {
            $ConnectionCheck = Invoke-TrackerPython @("-m", "app.cli", "check-db-connection")
            $ConnectionMessage = $ConnectionCheck.Output
            if ($ConnectionCheck.ExitCode -eq 0) {
                $Connected = $true
                break
            }
        }
        Start-Sleep -Seconds 1
    } while ([DateTime]::UtcNow -lt $Deadline)

    if (-not $Connected) {
        throw "MySQL service '$MySqlServiceName' did not accept the configured connection within $MySqlStartTimeoutSeconds seconds. Check the service status, DATABASE_URL host/port/database/user/password, and MySQL error log. Last check: $ConnectionMessage"
    }
    Write-Host "MySQL is ready."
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
