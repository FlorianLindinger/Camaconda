:: Runs project_copy.py with the launcher's Python: updates data/project_files, the copy of the
:: template's files outside DONT_CHANGE ("Create missing project files.cmd" uses it). --check only reports.
@echo off
setlocal EnableExtensions DisableDelayedExpansion
if not defined PYAPP_TERMINAL_TITLE set "PYAPP_TERMINAL_TITLE=%~nx0"
set "PYAPP_TOOL=project_copy.py"
call "%~dp0..\src\_run_tool.bat" %*
exit /b %ERRORLEVEL%
