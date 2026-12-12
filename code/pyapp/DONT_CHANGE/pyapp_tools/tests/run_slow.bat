@echo off
setlocal EnableExtensions DisableDelayedExpansion
if not defined PYAPP_TERMINAL_TITLE set "PYAPP_TERMINAL_TITLE=%~nx0"
rem Run the "slow" group of the launcher's tests (dev tools with the real uv; downloads); see README.md and src\groups.py next to this file.
rem Without PYAPP_SLOW_TESTS=1 the group is skipped, so this launcher sets it.
set "PYAPP_SLOW_TESTS=1"
call "%~dp0run_all.bat" slow %*
exit /b %ERRORLEVEL%
