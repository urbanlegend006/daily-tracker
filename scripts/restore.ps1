param(
    [Parameter(Mandatory = $true)][string]$File
)
$ErrorActionPreference = "Stop"

$ProjectRoot = Split-Path -Parent $PSScriptRoot
Set-Location $ProjectRoot

Write-Host "Stop the Daily Tracker application before restoring."
$answer = Read-Host "Restore '$File' over the current database? Type YES to continue"
if ($answer -ne "YES") {
    Write-Host "Restore cancelled."
    exit 1
}
& .\.venv\Scripts\python.exe -m app.cli restore $File --yes
if ($LASTEXITCODE -ne 0) { throw "Restore failed." }
