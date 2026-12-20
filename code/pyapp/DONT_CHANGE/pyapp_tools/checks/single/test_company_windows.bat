@echo off
setlocal EnableExtensions DisableDelayedExpansion
set "PYAPP_TOOL=test_company_windows.py"
call "%~dp0..\..\src\_run_tool.bat" %*
exit /b %ERRORLEVEL%
