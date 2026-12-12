@echo off
setlocal EnableExtensions DisableDelayedExpansion
if not defined PYAPP_TERMINAL_TITLE set "PYAPP_TERMINAL_TITLE=%~nx0"
rem Run the "app" group of the launcher's tests (starting and ending an app); see README.md and src\groups.py next to this file.
call "%~dp0run_all.bat" app %*
exit /b %ERRORLEVEL%
