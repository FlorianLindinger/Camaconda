@echo off
rem Keep the filename of the outer tool launcher when a batch forwards to another.
if defined PYAPP_TERMINAL_TITLE (
    setlocal EnableDelayedExpansion
    title !PYAPP_TERMINAL_TITLE!
    endlocal
)
rem tmp\ is not in Git (caches, locks, run folders): create it on the first start.
if not exist "%~dp0..\..\tmp\" mkdir "%~dp0..\..\tmp" 2>nul
rem Sets PYAPP_UV (uv.exe) and PYAPP_PYTHON (the Python that runs the launcher) for the caller.
rem No setlocal on purpose: the variables must reach the calling batch.
rem Fast path: reuse tmp\runtime.cmd while this project folder, developer_settings.py and
rem pyapp\generated\.python-version are unchanged and both executables still exist. Otherwise
rem resolve_runtime.bat finds or installs uv and Python.
rem The stamp contains this folder's path (a copied project must not use the original's uv/Python),
rem the time and size of developer_settings.py, the lines of the settings the bootstrap reads
rem (config.BOOTSTRAP_SETTINGS) and the content of .python-version. The time has only minute
rem resolution, so an edit of the same length within a minute is only seen through the values.
rem Not a hash: the one tool batch has for that, certutil, is distrusted by antivirus programs,
rem and this runs on every launch. "for /f" reads the file without starting another program.

rem ---- Build the "stamp": a text that changes whenever something changes that could need
rem ---- another uv or Python. Batch notes, for readers new to it:
rem   for %%F in ("file") do ...   runs the command once with %%F = that file. %%~tF is the file's
rem                                last-change time and %%~zF its size in bytes.
for %%F in ("%~dp0..\..\..\developer_settings.py") do set "PYAPP_STAMP_1=%%~tF#%%~zF"
rem Empty the eight variables PYAPP_S_1 ... PYAPP_S_8 (set "NAME=" deletes a variable).
for %%N in (1 2 3 4 5 6 7 8) do set "PYAPP_S_%%N="
rem Validation keeps these settings unindented one-line literals; "name: type = value" also works.
rem Like Python, the last assignment counts. A trailing comment is part of the value: harmless.
rem Read developer_settings.py line by line. "for /f" splits each line at ":", "=" and spaces
rem (delims); %%A gets the first word (the setting's name), %%B the rest (its value). Lines that
rem start with # (comments) are skipped (eol=#). usebackq allows the quoted file name.
for /f "usebackq eol=# tokens=1,* delims=:= " %%A in ("%~dp0..\..\..\developer_settings.py") do (
    if "%%A"=="python_version" set "PYAPP_S_1=%%B"
    if "%%A"=="python_source" set "PYAPP_S_2=%%B"
    if "%%A"=="uv_prefer" set "PYAPP_S_3=%%B"
    if "%%A"=="uv_install_if_missing" set "PYAPP_S_4=%%B"
    if "%%A"=="uv_version" set "PYAPP_S_5=%%B"
    if "%%A"=="register_python_globally" set "PYAPP_S_6=%%B"
    if "%%A"=="uv_cache" set "PYAPP_S_7=%%B"
    if "%%A"=="use_system_certificates" set "PYAPP_S_8=%%B"
)
set "PYAPP_STAMP_2=none"
rem "set /p NAME=<file" reads the first line of a file into a variable.
if exist "%~dp0..\..\..\generated\.python-version" set /p PYAPP_STAMP_2=<"%~dp0..\..\..\generated\.python-version"
rem The stamp is compared and passed on in quotes, so it must not contain any.
rem %NAME:"=% is the value with every " replaced by nothing, i.e. removed.
if defined PYAPP_S_1 set "PYAPP_S_1=%PYAPP_S_1:"=%"
if defined PYAPP_S_2 set "PYAPP_S_2=%PYAPP_S_2:"=%"
if defined PYAPP_S_3 set "PYAPP_S_3=%PYAPP_S_3:"=%"
if defined PYAPP_S_4 set "PYAPP_S_4=%PYAPP_S_4:"=%"
if defined PYAPP_S_5 set "PYAPP_S_5=%PYAPP_S_5:"=%"
if defined PYAPP_S_6 set "PYAPP_S_6=%PYAPP_S_6:"=%"
if defined PYAPP_S_7 set "PYAPP_S_7=%PYAPP_S_7:"=%"
if defined PYAPP_S_8 set "PYAPP_S_8=%PYAPP_S_8:"=%"
if defined PYAPP_STAMP_2 set "PYAPP_STAMP_2=%PYAPP_STAMP_2:"=%"
set "PYAPP_STAMP=%~dp0#%PYAPP_STAMP_1%#%PYAPP_STAMP_2%#%PYAPP_S_1%#%PYAPP_S_2%#%PYAPP_S_3%#%PYAPP_S_4%#%PYAPP_S_5%#%PYAPP_S_6%#%PYAPP_S_7%#%PYAPP_S_8%"
for %%N in (1 2 3 4 5 6 7 8) do set "PYAPP_S_%%N="
set "PYAPP_STAMP_1="
set "PYAPP_STAMP_2="
set "PYAPP_CACHED_STAMP="
set "PYAPP_APP_PYTHON="

rem ---- Fast path: tmp\runtime.cmd is written by the last successful run. It sets PYAPP_UV,
rem ---- PYAPP_PYTHON, PYAPP_APP_PYTHON (the project's Python, if not the same) and
rem ---- PYAPP_CACHED_STAMP. Reuse it only if the stamp is the same and the programs still exist; any "goto resolve" below means: find them again (slow path).
rem "call :load_cache" runs the lines from ":load_cache" down to its "exit /b", then comes back.
if exist "%~dp0..\..\tmp\runtime.cmd" call :load_cache
if not defined PYAPP_CACHED_STAMP goto resolve
if not "%PYAPP_CACHED_STAMP%"=="%PYAPP_STAMP%" goto resolve
if not exist "%PYAPP_PYTHON%" goto resolve
if not exist "%PYAPP_UV%" goto resolve
if defined PYAPP_APP_PYTHON if not exist "%PYAPP_APP_PYTHON%" goto resolve
exit /b 0

rem ---- Slow path: something changed or this is the first start.
:resolve
if defined PYAPP_STARTUP_PROFILE set "PYAPP_LOOKUP_RESOLVED=1"
rem A hidden start (see run.bat) could not show this slower work or its errors: it fails here, and
rem run.bat starts again in a visible window.
if "%PYAPP_HIDDEN_START%"=="1" exit /b 1
rem The stamp goes over as PYAPP_STAMP, not as an argument: "call" would expand a "%" or "^" in it again.
call "%%~dp0resolve_runtime.bat"
if errorlevel 1 exit /b 1
set "PYAPP_CACHED_STAMP="
call :load_cache
if not defined PYAPP_PYTHON (
    echo ERROR  The bootstrap did not record a Python interpreter.
    exit /b 1
)
exit /b 0

rem ---- Load tmp\runtime.cmd. A "code page" is how the console turns bytes into letters;
rem ---- chcp shows or changes it. 65001 is UTF-8, needed for paths with non-ASCII letters.
:load_cache
rem The cache is UTF-8 and is read with code page 65001, unless its first line says it is
rem plain ASCII (the usual case): then the three chcp calls are skipped.
set "PYAPP_CACHE_HEAD="
set /p PYAPP_CACHE_HEAD=<"%~dp0..\..\tmp\runtime.cmd"
if "%PYAPP_CACHE_HEAD%"=="rem ascii" (
    set "PYAPP_CACHE_HEAD="
    call "%%~dp0..\..\tmp\runtime.cmd"
    exit /b 0
)
set "PYAPP_CACHE_HEAD="
set "PYAPP_OLD_CP="
for /f "tokens=2 delims=:." %%C in ('chcp') do set "PYAPP_OLD_CP=%%C"
chcp 65001 >nul
call "%%~dp0..\..\tmp\runtime.cmd"
if defined PYAPP_OLD_CP chcp %PYAPP_OLD_CP% >nul
set "PYAPP_OLD_CP="
exit /b 0
