@echo off
setlocal EnableExtensions DisableDelayedExpansion
if not defined PYAPP_TERMINAL_TITLE set "PYAPP_TERMINAL_TITLE=%~nx0"
rem Run the "tools" group of the launcher's tests (the maintainer tools in pyapp_tools); see README.md and src\groups.py next to this file.
call "%~dp0run_all.bat" tools %*
exit /b %ERRORLEVEL%
