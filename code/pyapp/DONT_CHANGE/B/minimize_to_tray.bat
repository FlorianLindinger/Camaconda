@echo off
rem minimize_to_tray.bat: what the jump list's "Minimize to tray" runs (taskbar_jump_list entry "minimize_to_tray").
rem It asks every running copy of this app to hide its window into the system tray, or shows a
rem notification when none is running. It starts minimized and hides its console at once.
rem See W.bat for the batch basics.
setlocal EnableExtensions DisableDelayedExpansion
if not defined PYAPP_TERMINAL_TITLE set "PYAPP_TERMINAL_TITLE=Minimize to tray"
if not defined PYAPP_START_DIR set "PYAPP_START_DIR=%CD%"
cd /d "%~dp0"
rem Nobody can see a "Press Enter" prompt in a hidden console.
set "PYAPP_ENTRYPOINT_NO_PAUSE=1"
set "PYAPP_ENTRY_SCRIPT=%~dp0..\scripts\actions\tray_program.py"
call "%%~dp0..\scripts\bootstrap\run.bat" %%*
exit /b %ERRORLEVEL%
