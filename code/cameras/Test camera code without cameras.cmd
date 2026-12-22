@echo off
setlocal EnableExtensions DisableDelayedExpansion
rem Runs the automatic tests of the camera types and of the camera test. No camera is needed.
rem Arguments go to pytest, e.g. -k basler -v.
set "PYAPP_TERMINAL_TITLE=%~n0"
call "%~dp0..\tests\run_all_tests.cmd" tests/test_cameras.py tests/test_camera_check.py %*
exit /b %ERRORLEVEL%
