@echo off
setlocal EnableExtensions DisableDelayedExpansion
if not defined PYAPP_TERMINAL_TITLE set "PYAPP_TERMINAL_TITLE=%~nx0"
rem Opens a new problem report for this app in the browser (github_repository; off with problem_reports = False), with the versions
rem filled in. You see everything before sending. Batch basics: see DONT_CHANGE/B/W.bat.
call "%~dp0..\DONT_CHANGE\B\report.bat" app bug
exit /b %ERRORLEVEL%
