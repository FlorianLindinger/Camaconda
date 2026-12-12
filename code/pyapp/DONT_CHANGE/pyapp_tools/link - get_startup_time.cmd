@echo off
setlocal EnableExtensions DisableDelayedExpansion
if not defined PYAPP_TERMINAL_TITLE set "PYAPP_TERMINAL_TITLE=%~nx0"
call "%~dp0inspect\get_startup_time.bat" %*
exit /b %ERRORLEVEL%
