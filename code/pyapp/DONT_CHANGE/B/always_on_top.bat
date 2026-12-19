@echo off
rem always_on_top.bat: what the jump list's "Always on top (on/off)" runs (taskbar_jump_list entry "always_on_top").
rem It keeps the windows of every running copy of this app above other windows, or ends that when
rem they all are already; a notification tells when none is running. It starts minimized and hides its console at once.
rem See W.bat for the batch basics.
setlocal EnableExtensions DisableDelayedExpansion
if not defined PYAPP_TERMINAL_TITLE set "PYAPP_TERMINAL_TITLE=Always on top"
if not defined PYAPP_START_DIR set "PYAPP_START_DIR=%CD%"
cd /d "%~dp0"
rem Nobody can see a "Press Enter" prompt in a hidden console.
set "PYAPP_ENTRYPOINT_NO_PAUSE=1"
set "PYAPP_ENTRY_SCRIPT=%~dp0..\scripts\actions\always_on_top.py"
call "%%~dp0..\scripts\bootstrap\run.bat" %%*
exit /b %ERRORLEVEL%
