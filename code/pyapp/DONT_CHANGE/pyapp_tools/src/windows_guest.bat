@echo off
rem Copy only this file into shell:startup in the disposable Windows guest.
setlocal EnableExtensions DisableDelayedExpansion
set "input=\\VBOXSVR\PyAppInput"
set "output=\\VBOXSVR\PyAppOutput"
for /l %%i in (1,1,90) do (
    if exist "%input%\launcher.zip" if exist "%output%\" goto ready
    timeout /t 2 /nobreak >nul
)
exit /b 1

:ready
set "work=%TEMP%\PyApp test"
set "project=%work%\First run"
set "PYAPP_ENTRYPOINT_NO_PAUSE=1"
echo Testing PyApp-Template in a disposable Windows guest...
call :probe <nul >"%output%\bootstrap.log" 2>&1
set "result=%errorlevel%"
echo Guest exit code %result%
>"%output%\result.tmp" echo %result%
ren "%output%\result.tmp" done
exit /b %result%

:probe
ver
rem A new directory prevents a previous run from supplying the environment or the marker.
mkdir "%work%" || exit /b 1
cd /d "%work%" || exit /b 1
powershell.exe -NoProfile -NonInteractive -Command "$ErrorActionPreference='Stop'; if ([int](Get-ItemProperty 'HKLM:\SOFTWARE\Microsoft\Windows NT\CurrentVersion').CurrentBuildNumber -lt 17763) {throw 'Expected Windows 10 1809 or newer'}; $tools = Get-Command python.exe,python3.exe,uv.exe,git.exe -All -ErrorAction SilentlyContinue | Where-Object { $_.Source -notlike '*\Microsoft\WindowsApps\*' }; if ($tools) { $tools | Format-Table Name,Source; throw 'Expected no Python, uv or Git on PATH' }; Expand-Archive -LiteralPath ($env:input + '\launcher.zip') -DestinationPath $env:project"
if errorlevel 1 exit /b 1
if exist "%input%\offline.txt" goto offline
call "%project%\DONT_CHANGE\Create missing project files.cmd"
if errorlevel 1 exit /b 1
goto runtime

:offline
set "UV_OFFLINE=1"
powershell.exe -NoProfile -NonInteractive -Command "$ErrorActionPreference='Stop'; if (Get-NetAdapter -Physical | Where-Object Status -eq 'Up') {throw 'Network still connected'}; if (!(Test-Path ($env:project + '\code\pyapp\generated\uv\uv.exe'))) {throw 'No local uv'}"
if errorlevel 1 exit /b 1

:runtime
call "%project%\code\pyapp\DONT_CHANGE\scripts\bootstrap\ensure_runtime.bat"
if errorlevel 1 exit /b 1
if not exist "%PYAPP_UV%" exit /b 1
if not exist "%PYAPP_PYTHON%" exit /b 1
cd /d "%work%" || exit /b 1
"%PYAPP_UV%" --version || exit /b 1
"%PYAPP_PYTHON%" -B -X utf8 -u "%input%\windows_probe.py"
exit /b %errorlevel%
