:: Regenerate the launcher's bundled jump list ICOs from their source PNGs.
@echo off
setlocal EnableExtensions DisableDelayedExpansion
if not defined PYAPP_TERMINAL_TITLE set "PYAPP_TERMINAL_TITLE=%~nx0"
set "PYAPP_TOOL=regenerate_jump_list_icons.py"
call "%~dp0..\src\_run_tool.bat" %*
exit /b %ERRORLEVEL%
