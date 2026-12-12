@echo off
setlocal EnableExtensions DisableDelayedExpansion
if not defined PYAPP_TERMINAL_TITLE set "PYAPP_TERMINAL_TITLE=%~nx0"
rem Run all launcher regression tests (src next to this file); optional groups or file patterns,
rem e.g. browser or test_wrapper.py.
set "PYAPP_ENTRY_SCRIPT=%~dp0..\..\scripts\dev_tools\main.py"
call "%~dp0..\..\scripts\bootstrap\run.bat" test %*
exit /b %ERRORLEVEL%
