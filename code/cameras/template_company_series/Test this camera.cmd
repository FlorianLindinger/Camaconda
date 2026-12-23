@echo off
setlocal EnableExtensions DisableDelayedExpansion
rem Tests a camera of the type in this folder, also before the type is registered.
rem A copy of this file works in every camera folder: it takes the type from the folder's name.
rem Arguments go to ../check.py, e.g. --seconds 30.
for %%F in ("%~dp0.") do set "type_folder=%%~nxF"
title Test %type_folder%
set "PYAPP_TERMINAL_TITLE=Test %type_folder%"
call "%~dp0..\Test a camera.cmd" --type "%type_folder%" %*
exit /b %ERRORLEVEL%
