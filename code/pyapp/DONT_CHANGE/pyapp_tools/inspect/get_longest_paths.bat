:: Lists the longest paths of this project (also the files that appear later) or of another folder.
:: Usage: get_longest_paths.bat [count] [folder]; never fails. checks\single\check_path_lengths.bat checks them.
@echo off
setlocal EnableExtensions DisableDelayedExpansion
if not defined PYAPP_TERMINAL_TITLE set "PYAPP_TERMINAL_TITLE=%~nx0"
set "PYAPP_TOOL=check_path_lengths.py"
call "%~dp0..\src\_run_tool.bat" --report %*
exit /b %ERRORLEVEL%
