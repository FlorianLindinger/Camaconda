:: Runs ignore_local_environment_pins.py with the launcher's Python (the one the template itself resolved).
:: Arguments are passed on; see the docstring of ignore_local_environment_pins.py.
@echo off
setlocal EnableExtensions DisableDelayedExpansion
if not defined PYAPP_TERMINAL_TITLE set "PYAPP_TERMINAL_TITLE=%~nx0"
set "PYAPP_TOOL=ignore_local_environment_pins.py"
call "%~dp0..\src\_run_tool.bat" %*
exit /b %ERRORLEVEL%
