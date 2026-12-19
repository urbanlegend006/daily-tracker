@echo off
REM Seeds demo data (all active projects accessible; manual/automated metrics only; DE-/WT- entry codes).
setlocal
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0seed.ps1" %*
set "EXIT_CODE=%ERRORLEVEL%"
endlocal & exit /b %EXIT_CODE%
