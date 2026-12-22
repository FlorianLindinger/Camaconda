@echo off
setlocal EnableExtensions DisableDelayedExpansion
if not defined PYAPP_TERMINAL_TITLE set "PYAPP_TERMINAL_TITLE=%~nx0"
rem Runs all of the app's own tests (this folder) with the app's Python.
rem The launcher's tests are not included: they belong to the template, not to your app.
rem Arguments go to pytest or unittest, e.g. -k name -v. Batch basics: see ../pyapp/DONT_CHANGE/B/W.bat.
rem The window stays open at the end, so the result can be read after a double-click.
set "PYAPP_ENTRYPOINT_NO_PAUSE=1"
rem After Ctrl+C the tool waits itself, before cmd asks whether to terminate this batch file.
set "PYAPP_PAUSE_AFTER_CTRL_C=1"
call "%~dp0..\pyapp\DONT_CHANGE\B\run.bat" dev run-tests %*
set "tests_exit_code=%ERRORLEVEL%"
rem Get the ESC character into the variable esc; ESC sequences such as [1;37;41m color the text.
for /f %%e in ('echo prompt $E^| cmd /d') do set "esc=%%e"
rem The test runner reports success, skips or an empty selection. Also cover failures before Python starts.
if not "%tests_exit_code%"=="0" (
    title FAILED - App tests
    echo %esc%[1;37;41m FAILED %esc%[0m App test command failed. See above.
)
echo.
echo %esc%[90mPress any key to close this window.%esc%[0m
pause > nul
exit /b %tests_exit_code%
