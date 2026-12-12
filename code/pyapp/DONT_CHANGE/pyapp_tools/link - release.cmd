@echo off
setlocal EnableExtensions DisableDelayedExpansion
if not defined PYAPP_TERMINAL_TITLE set "PYAPP_TERMINAL_TITLE=%~nx0"
call "%~dp0maintain\release.bat" %*
exit /b %ERRORLEVEL%
