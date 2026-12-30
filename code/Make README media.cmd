@echo off
setlocal EnableExtensions DisableDelayedExpansion
if not defined PYAPP_TERMINAL_TITLE title %~n0
rem Makes the pictures and videos of the main README with a simulated beam and opens their folder:
rem Camaconda-media beside the repository, a Git worktree of the branch "media". Nothing is committed.
rem Close other programs first, or the videos may stutter. It takes about two minutes.
rem Arguments go to src/readme_media.py, e.g. --only camaconda.png, or --help.
rem Batch basics: see pyapp/DONT_CHANGE/B/W.bat.
set "PYTHONUTF8=1"
set "venv_python=%~dp0pyapp\generated\.venv\Scripts\python.exe"
for %%i in ("%~dp0..\..\Camaconda-media") do set "media_folder=%%~fi"
set "media_exit_code=1"
if not exist "%venv_python%" (
    echo Camaconda's Python environment is missing. Run "Setup" in the main folder first.
    goto :end
)
if not exist "%media_folder%\" git -C "%~dp0." worktree add "%media_folder%" media
if not exist "%media_folder%\" (
    echo The folder "%media_folder%" could not be created. See the message above.
    goto :end
)
rem Python finds the packages "cameras" and "src" from the code folder.
pushd "%~dp0"
"%venv_python%" -m src.readme_media "%media_folder%" %*
set "media_exit_code=%ERRORLEVEL%"
popd
if "%media_exit_code%"=="0" (
    echo.
    echo Look at each file. To show them in the README on GitHub, open a terminal in that folder and run:
    echo   git add -A
    echo   git commit -m "Update README pictures and videos"
    echo   git push origin media
    start "" "%media_folder%"
) else (
    echo Not all files could be made. See the messages above.
)
:end
echo.
echo Press any key to close this window.
pause > nul
exit /b %media_exit_code%
