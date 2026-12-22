@echo off
setlocal EnableExtensions DisableDelayedExpansion
rem Runs %PYAPP_ENTRY_SCRIPT% (a tool with a main() function) through scripts\entrypoint.py,
rem which applies the shared error and exit policy, with the launcher Python. -I -S: standard library only,
rem so application packages can never break the launcher itself. -X utf8: output and
rem files use UTF-8, so non-ASCII project paths also work when output is redirected.
rem Step 2 of a start (step 1 is a file in B\, see B\W.bat). The calling file set PYAPP_ENTRY_SCRIPT.
rem A no-terminal start, and the openers that set PYAPP_MAY_START_HIDDEN=1 (Settings, Edit-Code, Logs,
rem Crash-Logs, open_folder), may run in a console without any window: their shortcuts start them
rem with "conhost.exe --headless". Nobody could see progress or an error there, or press a key.
rem Such a hidden start only takes the fast path: anything slower (installing uv, Python or packages)
rem and every failure go to a visible, minimized window that starts again (:show_window below).
rem Callers that keep their own window open (PYAPP_ENTRYPOINT_NO_PAUSE=1) never start hidden.
set "PYAPP_HIDDEN_START="
if /i "%PYAPP_LAUNCH_MODE%"=="no_terminal" set "PYAPP_MAY_START_HIDDEN=1"
if "%PYAPP_MAY_START_HIDDEN%"=="1" if not "%PYAPP_VISIBLE_RESTART%"=="1" if not "%PYAPP_ENTRYPOINT_NO_PAUSE%"=="1" set "PYAPP_HIDDEN_START=1"
set "PYAPP_MAY_START_HIDDEN="
rem The lines in parentheses run together, only when the condition is true.
if not defined PYAPP_ENTRY_SCRIPT (
    echo ERROR  Missing launcher entry script.
    set "exit_code=2"
    goto failed
)
if not defined PYAPP_START_DIR set "PYAPP_START_DIR=%CD%"
rem Find uv and the Python that runs the launcher. ensure_runtime.bat leaves their paths in the
rem variables PYAPP_UV and PYAPP_PYTHON. It is quick when nothing changed since the last start.
if defined PYAPP_STARTUP_PROFILE set "PYAPP_LOOKUP_BEGIN=%TIME%"
rem Delay path expansion to CALL's second pass so literal percent signs survive.
:find_runtime
call "%%~dp0ensure_runtime.bat"
rem "if errorlevel 1" is true when the last exit code was 1 or higher, i.e. something failed.
if errorlevel 1 goto bootstrap_failed
if defined PYAPP_STARTUP_PROFILE set "PYAPP_LOOKUP_END=%TIME%"
rem Now run Python: entrypoint.py loads the entry script, calls its main() and turns errors into
rem readable messages. Everything from here on is Python.
rem After a failure this file, not Python, waits for a key: then the window also stays open when
rem Python itself cannot start or the launcher has a bug that stops it before its own error
rem handling. PYAPP_BATCH_PAUSES_ON_FAILURE tells entrypoint.py not to ask a second time.
set "PYAPP_BATCH_PAUSES_ON_FAILURE=1"
"%PYAPP_PYTHON%" -I -S -X utf8 "%~dp0..\entrypoint.py" "%PYAPP_ENTRY_SCRIPT%" %*
set "exit_code=%ERRORLEVEL%"
if "%exit_code%"=="0" exit /b 0
rem 130: stopped with Ctrl+C. entrypoint.py has waited already, before cmd asks "Terminate batch job (Y/N)?".
if "%exit_code%"=="130" if not "%PYAPP_HIDDEN_START%"=="1" exit /b 130
rem 1260: a company policy has blocked this Python since the last start. Look for uv and Python once more: that
rem finds another one or says what is blocked and what to do.
if not "%exit_code%"=="1260" goto failed
if defined PYAPP_LOOKED_AGAIN goto failed
set "PYAPP_LOOKED_AGAIN=1"
del /f /q "%~dp0..\..\tmp\runtime.cmd" 2>nul
goto find_runtime

:bootstrap_failed
set "exit_code=1"

rem Something failed and printed its message already; keep the window open so it can be read.
rem Callers that keep their own window open (Setup, the tests) set PYAPP_ENTRYPOINT_NO_PAUSE=1.
:failed
if "%PYAPP_HIDDEN_START%"=="1" goto show_window
if "%PYAPP_ENTRYPOINT_NO_PAUSE%"=="1" exit /b %exit_code%
echo.
echo Press any key to close this window.
pause >nul
exit /b %exit_code%

rem A hidden start that needs a window: run this file again in a visible, minimized console, like
rem the other shortcuts. "start" returns at once. The new console inherits these variables;
rem PYAPP_VISIBLE_RESTART=1 makes it a normal start, which shows its progress and errors.
:show_window
set "PYAPP_HIDDEN_START="
set "PYAPP_VISIBLE_RESTART=1"
start "" /min "%SystemRoot%\System32\conhost.exe" "%~f0" %*
exit /b 0
