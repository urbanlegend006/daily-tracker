param(
    [switch]$SkipBrowser,
    [switch]$SkipSeed,
    [ValidateSet("chrome", "msedge")]
    [string]$BrowserChannel = ""
)
$ErrorActionPreference = "Stop"

$ProjectRoot = Split-Path -Parent $PSScriptRoot
Set-Location $ProjectRoot
$Python = ".\.venv\Scripts\python.exe"

& $Python -m ruff format --check app tests
if ($LASTEXITCODE -ne 0) { throw "ruff format check failed" }
& $Python -m ruff check app tests
if ($LASTEXITCODE -ne 0) { throw "ruff lint failed" }
& $Python -m mypy app
if ($LASTEXITCODE -ne 0) { throw "mypy failed" }
& $Python tools\check_no_ai.py
if ($LASTEXITCODE -ne 0) { throw "AI-prohibition check failed" }

if (-not $SkipSeed) {
    Write-Host "Resetting and running random demo seed script before tests..."
    # Intentional: every default gate run recreates data.db with randomized demo data.
    # Pass -SkipSeed to keep the existing local database.
    & "$PSScriptRoot\seed.ps1" -Reset
    if ($LASTEXITCODE -ne 0) { throw "demo seed failed" }
}

# Backend suite in parallel. Coverage is measured in-process by the TestClient tests;
# the browser suite runs the app in a subprocess and adds no coverage, so it is excluded.
$BackendArgs = @("-n", "5", "--cov=app", "--cov-report=term-missing:skip-covered",
                 "--cov-fail-under=100", "--ignore=tests/e2e/test_browser.py",
                 "--ignore=tests/e2e/test_visual_regression.py",
                 "--ignore=tests/e2e/test_ui_coverage_gate.py")
& $Python -m pytest @BackendArgs
if ($LASTEXITCODE -ne 0) { throw "backend tests failed" }

if (-not $SkipBrowser) {
    # Browser tests share one live server/DB and write the coverage ledgers, so run serially.
    # Visual regression runs in its own module with a pristine database copy.
    $BrowserArgs = @("tests/e2e/test_browser.py", "tests/e2e/test_visual_regression.py")
    if ($BrowserChannel) { $BrowserArgs += @("--browser-channel", $BrowserChannel) }
    & $Python -m pytest @BrowserArgs
    if ($LASTEXITCODE -ne 0) { throw "browser tests failed" }

    & $Python -m pytest tests/e2e/test_ui_coverage_gate.py
    if ($LASTEXITCODE -ne 0) { throw "UI coverage gate failed" }
}
Write-Host "All quality checks passed."
