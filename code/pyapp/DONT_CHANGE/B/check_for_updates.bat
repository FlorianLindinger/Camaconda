@echo off
rem check_for_updates.bat: what the jump list's "Check for updates" runs (taskbar_jump_list entry "check_for_updates").
rem It asks GitHub now for a newer release of the app (check_for_app_updates) and shows the answer,
rem or why there is none, in its terminal window. "check_for_updates.bat choose" is the entry "change_version": it
rem lists all releases to install another one.
rem See W.bat for the batch basics.
setlocal EnableExtensions DisableDelayedExpansion
if not defined PYAPP_TERMINAL_TITLE if "%~1"=="choose" set "PYAPP_TERMINAL_TITLE=Change version"
if not defined PYAPP_TERMINAL_TITLE set "PYAPP_TERMINAL_TITLE=Check for updates"
if not defined PYAPP_START_DIR set "PYAPP_START_DIR=%CD%"
cd /d "%~dp0"
set "PYAPP_ENTRY_SCRIPT=%~dp0..\scripts\actions\check_for_updates.py"
call "%%~dp0..\scripts\bootstrap\run.bat" %%*
exit /b %ERRORLEVEL%
