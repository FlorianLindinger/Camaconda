@echo off
rem Turns a download of only this DONT_CHANGE folder into a project, or restores deleted project files.
rem   1. Outside code\pyapp, this folder moves there first: X\DONT_CHANGE and X\code\DONT_CHANGE
rem      both become X\code\pyapp\DONT_CHANGE. A DONT_CHANGE already there stops it.
rem   2. Every template file outside DONT_CHANGE that the project lacks (Setup, README.md,
rem      code\main.py, developer_settings.py, ...) is copied from data\project_files; the icons are
rem      built from icon.png. Existing files are never replaced; the list names them.
rem Run Setup afterwards. Batch basics: see B\W.bat.
setlocal EnableExtensions DisableDelayedExpansion
if not defined PYAPP_TERMINAL_TITLE set "PYAPP_TERMINAL_TITLE=%~nx0"
setlocal EnableDelayedExpansion
title !PYAPP_TERMINAL_TITLE!
endlocal
rem This window owns the final prompt; the moved copy of this file (step 1) keeps the first choice.
if not defined PYAPP_PROJECT_FILES_PAUSE (
    if "%PYAPP_ENTRYPOINT_NO_PAUSE%"=="1" (set "PYAPP_PROJECT_FILES_PAUSE=0") else (set "PYAPP_PROJECT_FILES_PAUSE=1")
)
set "PYAPP_ENTRYPOINT_NO_PAUSE=1"
rem After Ctrl+C the tool waits itself, before cmd asks whether to terminate this batch file.
if "%PYAPP_PROJECT_FILES_PAUSE%"=="1" set "PYAPP_PAUSE_AFTER_CTRL_C=1"
set "exit_code=1"

rem ---- Step 1: where this folder is and where it belongs. %%~fF is the full path, %%~nxF its last part.
for %%F in ("%~dp0.") do set "launcher=%%~fF"
for %%F in ("%launcher%\..") do set "parent=%%~fF"
for %%F in ("%launcher%\..") do set "parent_name=%%~nxF"
for %%F in ("%launcher%\..\..") do set "grandparent_name=%%~nxF"
set "pyapp=%parent%\code\pyapp"
if /i "%parent_name%"=="code" set "pyapp=%parent%\pyapp"
if /i "%parent_name%"=="pyapp" if /i "%grandparent_name%"=="code" set "pyapp=%parent%"
for %%F in ("%pyapp%\DONT_CHANGE") do set "target=%%~fF"
if /i "%target%"=="%launcher%" goto create
if exist "%target%\" goto target_exists
echo Moving this folder to "%target%" ...
mkdir "%pyapp%" 2>nul
if not exist "%pyapp%\" goto move_failed
rem cmd reads a batch file one line at a time from its path, and that path is about to move. So the
rem window leaves the folder first, and the moved copy starts on the same line. Without "call", cmd
rem never comes back to this file (which would fail: it is gone); the copy's exit code is the result.
cd /d "%parent%"
move "%launcher%" "%target%" >nul && "%target%\%~nx0"
goto move_failed

rem ---- Step 2: create the missing files.
:create
set "files=%~dp0data\project_files"
if not exist "%files%\" goto no_files
set "PYAPP_PROJECT_FILES_CREATED="
if exist "%~dp0..\developer_settings.py" goto run
rem The bootstrap below reads developer_settings.py, so it is copied first.
copy "%files%\code\pyapp\developer_settings.py" "%~dp0..\developer_settings.py" >nul
if errorlevel 1 goto failed
set "PYAPP_PROJECT_FILES_CREATED=code/pyapp/developer_settings.py"
:run
rem Python does the rest: scripts\bootstrap\run.bat finds or installs uv and Python, as Setup would.
set "PYAPP_ENTRY_SCRIPT=%~dp0scripts\actions\create_project_files.py"
call "%%~dp0scripts\bootstrap\run.bat"
set "exit_code=%ERRORLEVEL%"
goto finish

:target_exists
echo ERROR  "%target%" already exists. To update that launcher, use the dev tool update-launcher.
goto finish

:move_failed
echo ERROR  This folder could not be moved to "%target%".
echo        Close programs that use it (editors, terminals, Explorer windows inside it), then try again.
goto finish

:no_files
echo ERROR  "%files%" is missing. Download the launcher again: it is part of DONT_CHANGE.
goto finish

:failed
echo ERROR  developer_settings.py could not be copied from "%files%".

:finish
if "%PYAPP_PROJECT_FILES_PAUSE%"=="1" echo.
if "%PYAPP_PROJECT_FILES_PAUSE%"=="1" echo Press any key to close this window.
if "%PYAPP_PROJECT_FILES_PAUSE%"=="1" pause >nul
exit /b %exit_code%
