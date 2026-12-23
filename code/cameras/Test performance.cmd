@echo off
setlocal EnableExtensions DisableDelayedExpansion
if not defined PYAPP_TERMINAL_TITLE title %~n0
rem Shows how many frames per second Camaconda reaches on this computer and what limits it.
rem It uses artificial images. No camera is needed. Close other programs for a reliable result.
rem Arguments go to src/performance_test.py, e.g. --size 1920x1200 --bits 12 --fps 60, or --help.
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
"%venv_python%" -m src.performance_test %*
set "test_exit_code=%ERRORLEVEL%"
popd
:end
echo.
echo Press any key to close this window.
pause > nul
exit /b %test_exit_code%
