:: Runs check_path_lengths.py with the launcher's Python (the one the template itself resolved).
:: Arguments are passed on; see the docstring of check_path_lengths.py.
@echo off
setlocal EnableExtensions DisableDelayedExpansion
if not defined PYAPP_TERMINAL_TITLE set "PYAPP_TERMINAL_TITLE=%~nx0"
set "PYAPP_TOOL=check_path_lengths.py"
call "%~dp0..\..\src\_run_tool.bat" %*
exit /b %ERRORLEVEL%
