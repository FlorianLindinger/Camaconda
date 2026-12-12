:: A build of every compilation preset (Nuitka: minutes each).
:: Runs check_all.py compile with the launcher's Python; more arguments are passed on.
@echo off
setlocal EnableExtensions DisableDelayedExpansion
if not defined PYAPP_TERMINAL_TITLE set "PYAPP_TERMINAL_TITLE=%~nx0"
set "PYAPP_TOOL=check_all.py"
call "%~dp0..\src\_run_tool.bat" compile %*
exit /b %ERRORLEVEL%
