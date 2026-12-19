:: Full checks include online and offline Windows 11 VirtualBox clones. See pyapp_tools/README.md for setup.
:: Runs check_all.py full with the launcher's Python; more arguments are passed on.
@echo off
setlocal EnableExtensions DisableDelayedExpansion
if not defined PYAPP_TERMINAL_TITLE set "PYAPP_TERMINAL_TITLE=%~nx0"
set "PYAPP_TOOL=check_all.py"
call "%~dp0..\src\_run_tool.bat" full %*
exit /b %ERRORLEVEL%
