:: Runs release.py with the launcher's Python (the one the template itself resolved).
:: No "run again" here: Enter would bump the version a second time.
@echo off
setlocal EnableExtensions DisableDelayedExpansion
if not defined PYAPP_TERMINAL_TITLE set "PYAPP_TERMINAL_TITLE=%~nx0"
call "%~dp0..\..\scripts\bootstrap\ensure_runtime.bat"
if errorlevel 1 (
    pause
    exit /b 1
)
set "PYAPP_TOOL=release.py"
"%PYAPP_PYTHON%" "%~dp0..\src\release.py" %*
set "exit_code=%ERRORLEVEL%"
echo.
pause
exit /b %exit_code%
