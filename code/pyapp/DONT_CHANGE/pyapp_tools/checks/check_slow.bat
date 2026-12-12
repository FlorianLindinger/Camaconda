:: Slow tests, Python 3.8 and newest, fresh clone, browser page, app tests (minutes, internet).
:: Runs check_all.py slow with the launcher's Python; more arguments are passed on.
@echo off
setlocal EnableExtensions DisableDelayedExpansion
if not defined PYAPP_TERMINAL_TITLE set "PYAPP_TERMINAL_TITLE=%~nx0"
set "PYAPP_TOOL=check_all.py"
call "%~dp0..\src\_run_tool.bat" slow %*
exit /b %ERRORLEVEL%
