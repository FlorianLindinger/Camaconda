:: What the pre-push hook runs: check_static and the launcher tests (about a minute).
:: Runs check_all.py quick with the launcher's Python; more arguments are passed on.
@echo off
setlocal EnableExtensions DisableDelayedExpansion
if not defined PYAPP_TERMINAL_TITLE set "PYAPP_TERMINAL_TITLE=%~nx0"
set "PYAPP_TOOL=check_all.py"
call "%~dp0..\src\_run_tool.bat" quick %*
exit /b %ERRORLEVEL%
