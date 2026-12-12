@echo off
setlocal EnableExtensions DisableDelayedExpansion
if not defined PYAPP_TERMINAL_TITLE set "PYAPP_TERMINAL_TITLE=%~nx0"
call "%~dp0checks\check_all.bat" %*
exit /b %ERRORLEVEL%
