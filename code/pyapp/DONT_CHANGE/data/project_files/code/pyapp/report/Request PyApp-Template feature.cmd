@echo off
setlocal EnableExtensions DisableDelayedExpansion
if not defined PYAPP_TERMINAL_TITLE set "PYAPP_TERMINAL_TITLE=%~nx0"
rem Opens a new feature request for PyApp-Template, the launcher this app is built on.
rem Batch basics: see DONT_CHANGE/B/W.bat.
call "%~dp0..\DONT_CHANGE\B\report.bat" template feature
rem When the launcher cannot even start, open the plain form.
if errorlevel 1 start "" "https://github.com/FlorianLindinger/PyApp-Template/issues/new?template=feature.yml"
exit /b 0
