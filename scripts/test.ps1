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

& $Python -m ruff format --check app tests tools
if ($LASTEXITCODE -ne 0) { throw "ruff format check failed" }
& $Python -m ruff check app tests tools
if ($LASTEXITCODE -ne 0) { throw "ruff lint failed" }
& $Python -m mypy app
if ($LASTEXITCODE -ne 0) { throw "mypy failed" }
& $Python -m bandit -r app -q -lll
if ($LASTEXITCODE -ne 0) { throw "bandit security check failed" }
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
                 "--cov-fail-under=100", "--ignore-glob=tests/e2e/test_browser_*.py",
                 "--ignore=tests/e2e/test_visual_regression.py",
                 "--ignore=tests/e2e/test_ui_coverage_gate.py")
& $Python -m pytest @BackendArgs
if ($LASTEXITCODE -ne 0) { throw "backend tests failed" }

if (-not $SkipBrowser) {
    # Each browser module owns its own database copy and live server, and writes per-worker
    # coverage ledgers, so the modules can run in parallel (xdist loadfile = one module per worker).
    Remove-Item -Recurse -Force "tests/e2e/.coverage_data" -ErrorAction SilentlyContinue
    $BrowserModules = @(
        "tests/e2e/test_browser_entries.py",
        "tests/e2e/test_browser_projects.py",
        "tests/e2e/test_browser_ui_shell.py",
        "tests/e2e/test_browser_admin.py",
        "tests/e2e/test_browser_account.py",
        "tests/e2e/test_browser_responsive_layouts.py",
        "tests/e2e/test_browser_ui_design.py",
        "tests/e2e/test_browser_leaves_design.py",
        "tests/e2e/test_browser_feature_updates.py",
        "tests/e2e/test_browser_ui_improvement.py",
        "tests/e2e/test_browser_ui_remediation.py",
        "tests/e2e/test_browser_visual_theme.py",
        "tests/e2e/test_browser_axe_dark.py",
        "tests/e2e/test_browser_axe_light.py",
        "tests/e2e/test_visual_regression.py"
    )
    # 2 workers keeps Chromium memory stable on a VDI (4+ workers can crash workers).
    $BrowserArgs = @("-n", "2", "--dist", "loadfile") + $BrowserModules
    if ($BrowserChannel) { $BrowserArgs += @("--browser-channel", $BrowserChannel) }
    & $Python -m pytest @BrowserArgs
    if ($LASTEXITCODE -ne 0) { throw "browser tests failed" }

    & $Python -m pytest tests/e2e/test_ui_coverage_gate.py
    if ($LASTEXITCODE -ne 0) { throw "UI coverage gate failed" }
}
Write-Host "All quality checks passed."
