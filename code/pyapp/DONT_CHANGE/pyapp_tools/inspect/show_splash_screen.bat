:: Preview the splash with the current app name and icon; --seconds controls the duration.
@echo off
setlocal EnableExtensions DisableDelayedExpansion
if not defined PYAPP_TERMINAL_TITLE set "PYAPP_TERMINAL_TITLE=%~nx0"
set "PYAPP_TOOL=preview_splash.py"
call "%~dp0..\src\_run_tool.bat" %*
exit /b %ERRORLEVEL%
