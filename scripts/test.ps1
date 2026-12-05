param(
    [switch]$SkipBrowser,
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

$PytestArgs = @("--cov=app", "--cov-report=term-missing:skip-covered",
                "--cov-fail-under=100", "--ignore=tests/e2e/test_ui_coverage_gate.py")
if ($SkipBrowser) { $PytestArgs += @("--ignore=tests/e2e/test_browser.py") }
elseif ($BrowserChannel) { $PytestArgs += @("--browser-channel", $BrowserChannel) }
& $Python -m pytest @PytestArgs
if ($LASTEXITCODE -ne 0) { throw "tests failed" }
if (-not $SkipBrowser) {
    & $Python -m pytest tests/e2e/test_ui_coverage_gate.py
    if ($LASTEXITCODE -ne 0) { throw "UI coverage gate failed" }
}
Write-Host "All quality checks passed."
