@echo off
setlocal EnableExtensions DisableDelayedExpansion
if not defined PYAPP_TERMINAL_TITLE (
    if /i "%~1"=="setup" set "PYAPP_TERMINAL_TITLE=Setup"
    if /i "%~1"=="icons" set "PYAPP_TERMINAL_TITLE=Regenerate icons"
    if /i "%~1"=="icons-help" title Icon help
    if /i "%~1"=="dev" title Developer Tools
)
rem The one file the scripts outside DONT_CHANGE start (setup, dev tools, icons), because those
rem scripts stay behind when a project updates by replacing that folder. It lives in B with the
rem shortcut targets: like them, its path must stay the same (PROTECTED_PATHS in pyapp_settings.py).
rem   run.bat setup | icons | icons-help | dev [command] [arguments]
rem See W.bat for the batch basics. %~1 is the first argument without surrounding quotes;
rem "if /i" compares without caring about upper or lower case. Each line below picks the launcher
rem Python file for one command; an unknown command leaves the variable empty.
set "PYAPP_ENTRY_SCRIPT="
set "PYAPP_MISSING_FILE="
if /i "%~1"=="setup" set "PYAPP_ENTRY_SCRIPT=%~dp0..\scripts\actions\setup.py"
if /i "%~1"=="icons" set "PYAPP_ENTRY_SCRIPT=%~dp0..\scripts\actions\gen_icons.py"
if /i "%~1"=="dev" set "PYAPP_ENTRY_SCRIPT=%~dp0..\scripts\dev_tools\main.py"
if /i "%~1"=="icons-help" goto icons_help
rem "goto label" jumps to the line ":label" further down.
if not defined PYAPP_ENTRY_SCRIPT goto unknown
rem A missing file would only show as "path not found" or a traceback, so name it here.
for %%F in ("scripts\bootstrap\run.bat" "scripts\entrypoint.py" "scripts\actions\setup.py" "pyapp_settings.py" "data\developer_settings_default.py") do (
    if not exist "%~dp0..\%%~F" set "PYAPP_MISSING_FILE=%%~F"
)
if defined PYAPP_MISSING_FILE goto launcher_incomplete
if not exist "%~dp0..\..\developer_settings.py" goto no_settings
rem The command word itself is passed on too; the Python tool reads its own arguments after it.
call "%%~dp0..\scripts\bootstrap\run.bat" %%*
exit /b %ERRORLEVEL%

:icons_help
rem The instructions are code\pyapp\icons\README.md; open it in Notepad.
start "" "%SystemRoot%\System32\notepad.exe" "%~dp0..\..\icons\README.md"
exit /b 0

:launcher_incomplete
for %%F in ("%~dp0..") do echo  ERROR  The launcher folder "%%~fF" is incomplete.
echo        Missing: %PYAPP_MISSING_FILE%
echo        Download PyApp-Template-launcher-X.zip and replace the DONT_CHANGE folder with the one in it:
echo        https://github.com/FlorianLindinger/PyApp-Template/releases
echo        Your code and settings are outside that folder and stay.
exit /b 1

:no_settings
for %%F in ("%~dp0..\..") do echo  ERROR  "%%~fF\developer_settings.py" is missing.
echo        Restore it from Git or a backup. Without one, "Create missing project files.cmd" in
echo        code\pyapp\DONT_CHANGE makes a new file with the default settings.
exit /b 1

:unknown
echo ERROR  Unknown command. Use: run.bat setup, icons, icons-help or dev [command].
exit /b 2
