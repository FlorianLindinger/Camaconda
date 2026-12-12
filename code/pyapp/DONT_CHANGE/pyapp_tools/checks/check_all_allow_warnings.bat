:: Run check_all with Pyrefly warnings allowed. Errors still fail.
@echo off
setlocal EnableExtensions DisableDelayedExpansion
if not defined PYAPP_TERMINAL_TITLE set "PYAPP_TERMINAL_TITLE=%~nx0"
call "%~dp0check_all.bat" --allow-warnings %*
exit /b %ERRORLEVEL%
