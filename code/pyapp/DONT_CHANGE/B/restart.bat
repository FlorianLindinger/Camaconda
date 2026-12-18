@echo off
rem restart.bat: what the jump list's "Restart" runs (taskbar_jump_list entry "restart"). Arguments: the
rem shortcut target and its argument of the button it was clicked on. It stops every running copy of
rem this app, then starts it again the same way. It starts minimized and hides its console at once.
rem See W.bat for the batch basics.
setlocal EnableExtensions DisableDelayedExpansion
if not defined PYAPP_TERMINAL_TITLE set "PYAPP_TERMINAL_TITLE=Restart"
if not defined PYAPP_START_DIR set "PYAPP_START_DIR=%CD%"
cd /d "%~dp0"
rem Nobody can see a "Press Enter" prompt in a hidden console.
set "PYAPP_ENTRYPOINT_NO_PAUSE=1"
set "PYAPP_ENTRY_SCRIPT=%~dp0..\scripts\actions\restart_program.py"
call "%%~dp0..\scripts\bootstrap\run.bat" %%*
exit /b %ERRORLEVEL%
