@echo off
rem report.bat: opens a new problem report or feature request in the browser. Arguments: "app" or "template", then "bug" or "feature".
rem Run by the jump list's "Report a problem" / "Request a feature" (started minimized) and by the
rem .cmd files in code\pyapp\bugs_and_feature_requests. "template" reports go to PyApp-Template itself.
rem See W.bat for the batch basics.
setlocal EnableExtensions DisableDelayedExpansion
if not defined PYAPP_TERMINAL_TITLE (
    if /i "%~2"=="feature" (
        set "PYAPP_TERMINAL_TITLE=Request a feature"
    ) else (
        set "PYAPP_TERMINAL_TITLE=Report a problem"
    )
)
if not defined PYAPP_START_DIR set "PYAPP_START_DIR=%CD%"
cd /d "%~dp0"
set "PYAPP_ENTRY_SCRIPT=%~dp0..\scripts\actions\report_issue.py"
call "%%~dp0..\scripts\bootstrap\run.bat" %%*
exit /b %ERRORLEVEL%
