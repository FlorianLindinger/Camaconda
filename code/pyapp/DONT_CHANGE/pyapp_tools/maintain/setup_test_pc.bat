@echo off
rem Installs what the launcher's checks need on this PC and says what you have to do yourself.
setlocal EnableExtensions DisableDelayedExpansion
"%SystemRoot%\System32\WindowsPowerShell\v1.0\powershell.exe" -NoProfile -ExecutionPolicy Bypass -File "%~dp0..\src\setup_test_pc.ps1" %*
set "result=%ERRORLEVEL%"
echo.
pause
exit /b %result%
