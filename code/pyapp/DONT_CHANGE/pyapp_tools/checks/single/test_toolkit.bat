:: Runs test_toolkit.py with the launcher's Python (the one the template itself resolved).
:: Arguments are passed on; see the docstring of test_toolkit.py.
@echo off
setlocal EnableExtensions DisableDelayedExpansion
if not defined PYAPP_TERMINAL_TITLE set "PYAPP_TERMINAL_TITLE=%~nx0"
set "PYAPP_TOOL=test_toolkit.py"
call "%~dp0..\..\src\_run_tool.bat" %*
exit /b %ERRORLEVEL%
