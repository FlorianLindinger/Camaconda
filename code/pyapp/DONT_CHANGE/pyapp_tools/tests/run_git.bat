@echo off
setlocal EnableExtensions DisableDelayedExpansion
if not defined PYAPP_TERMINAL_TITLE set "PYAPP_TERMINAL_TITLE=%~nx0"
rem Run the "git" group of the launcher's tests (the Git hooks and their checks); see README.md and src\groups.py next to this file.
call "%~dp0run_all.bat" git %*
exit /b %ERRORLEVEL%
