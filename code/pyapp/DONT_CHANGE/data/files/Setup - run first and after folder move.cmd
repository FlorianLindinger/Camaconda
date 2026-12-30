@echo off
rem Setup: prepares uv, Python and the packages, then creates the shortcuts for this folder.
rem The work is done by code/pyapp/DONT_CHANGE/scripts/actions/setup.py; this file starts it and keeps the
rem window open at the end. Batch basics are explained in code/pyapp/DONT_CHANGE/B/W.bat.
setlocal EnableExtensions DisableDelayedExpansion
if not defined PYAPP_TERMINAL_TITLE set "PYAPP_TERMINAL_TITLE=%~nx0"
setlocal EnableDelayedExpansion
title !PYAPP_TERMINAL_TITLE!
endlocal
rem Opened inside a ZIP, Windows unpacks only this file, so the rest of the project is missing.
for %%F in ("%~dp0code\pyapp\DONT_CHANGE\B\run.bat") do if not exist "%%~F" goto not_extracted
:: This outer window owns the final prompt, even if the child shell exits.
set "PYAPP_ENTRYPOINT_NO_PAUSE=1"
rem After Ctrl+C the tool waits itself, before cmd asks whether to terminate this batch file.
set "PYAPP_PAUSE_AFTER_CTRL_C=1"
rem Run Setup in a second command interpreter (%ComSpec% is cmd.exe): even if something in it
rem closes its shell, this window survives to show the result. The ^" marks keep the inner quotes.
"%ComSpec%" /d /s /c ^""%~dp0code\pyapp\DONT_CHANGE\B\run.bat" setup^"
set "setup_exit_code=%ERRORLEVEL%"
:: setup.py prints the success message itself; a failure may happen before Python runs.
rem Get the ESC character into the variable esc; ESC sequences such as [1;37;41m color the text.
for /f %%e in ('echo prompt $E^| cmd /d') do set "esc=%%e"
rem 92 is green, 91 red: the color of the last line.
set "prompt_color=92"
if not "%setup_exit_code%"=="0" (
    set "prompt_color=91"
    echo.
    echo %esc%[1;37;41m ERROR %esc%[0m Setup failed. Exit code: %setup_exit_code%
    echo Review the messages above before trying again.
    title Setup failed
)
echo.
echo %esc%[%prompt_color%mPress any key to close this setup window.%esc%[0m
rem pause waits for a key; "> nul" hides its "Press any key" text, which is printed above instead.
pause > nul
exit /b %setup_exit_code%

:not_extracted
title Setup failed
echo.
if exist "%~dp0code\" goto no_launcher
echo  ERROR  The "code" folder is not next to this file. Is this still inside the ZIP file?
echo.
echo Extract the ZIP first: right-click it, choose "Extract All...", then run Setup in the extracted folder.
goto failed_end

:no_launcher
echo  ERROR  The launcher is missing: "%~dp0code\pyapp\DONT_CHANGE"
echo.
if exist "%~dp0code\pyapp\generated\backups\" (
    echo An interrupted launcher update leaves the previous version in code\pyapp\generated\backups.
    echo Move the newest folder whose name has only digits, such as 261207022207, to code\pyapp
    echo and rename it to DONT_CHANGE. Folders named app-... are backups of the app, not of the launcher.
    echo.
)
echo Download PyApp-Template-launcher-X.zip and put its DONT_CHANGE folder into code\pyapp:
echo https://github.com/FlorianLindinger/PyApp-Template/releases/latest

:failed_end
echo.
echo Press any key to close this setup window.
pause > nul
exit /b 1
