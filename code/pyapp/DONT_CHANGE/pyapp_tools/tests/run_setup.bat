@echo off
setlocal EnableExtensions DisableDelayedExpansion
if not defined PYAPP_TERMINAL_TITLE set "PYAPP_TERMINAL_TITLE=%~nx0"
rem Run the "setup" group of the launcher's tests (settings, environment, uv and Python); see README.md and src\groups.py next to this file.
call "%~dp0run_all.bat" setup %*
exit /b %ERRORLEVEL%
