@echo off
setlocal EnableExtensions DisableDelayedExpansion
if not defined PYAPP_TERMINAL_TITLE title %~n0
rem Shows the connected cameras, asks for one and tests it the way Camaconda uses it (check.py).
rem Close Camaconda and other programs that use the camera first.
rem Arguments go to check.py, e.g. --simulate for a try without a camera, or --help.
rem Batch basics: see ../pyapp/DONT_CHANGE/B/W.bat.
set "PYTHONUTF8=1"
set "venv_python=%~dp0..\pyapp\generated\.venv\Scripts\python.exe"
if not exist "%venv_python%" (
    echo Camaconda's Python environment is missing. Run "Setup" in the main folder first.
    set "test_exit_code=1"
    goto :end
)
rem Python finds the packages "cameras" and "src" from the code folder.
pushd "%~dp0.."
"%venv_python%" -m cameras.check --choose %*
set "test_exit_code=%ERRORLEVEL%"
popd
:end
echo.
echo Press any key to close this window.
pause > nul
exit /b %test_exit_code%
