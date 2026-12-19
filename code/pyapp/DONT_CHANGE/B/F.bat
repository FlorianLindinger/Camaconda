@echo off
setlocal EnableExtensions DisableDelayedExpansion
if not defined PYAPP_TERMINAL_TITLE set "PYAPP_TERMINAL_TITLE=Open folder"
rem F.bat: what the open_folder shortcut runs: opens the folder of open_folder_path in Explorer.
rem See W.bat for the batch basics. The Python action reads open_folder_path from the settings on
rem every click, so the shortcut follows the setting without running Setup again.
if not defined PYAPP_START_DIR set "PYAPP_START_DIR=%CD%"
cd /d "%~dp0"
rem The shortcut runs this with "conhost.exe --headless"; run.bat shows a window only when needed.
set "PYAPP_MAY_START_HIDDEN=1"
set "PYAPP_ENTRY_SCRIPT=%~dp0..\scripts\actions\open_folder.py"
call "%%~dp0..\scripts\bootstrap\run.bat" folder
exit /b %ERRORLEVEL%
