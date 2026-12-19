@echo off
setlocal EnableExtensions DisableDelayedExpansion
set "vmScript=%~dp0..\src\setup_windows_vm.ps1"
if not exist "%vmScript%" set "vmScript=%~dp0setup_windows_vm.ps1"
if /I "%~1"=="--help" goto usage
if not "%~1"=="" goto arguments

echo Prepare the Windows 11 test VM
echo [1] Create a VM from a Windows 11 ISO
echo [2] Configure the test account ^(run as administrator inside the VM^)
echo [3] Save the test snapshot ^(run on the host^)
echo [4] Do all three without anyone at the VM ^(about an hour^)
choice.exe /C 1234Q /N /M "Choose 1, 2, 3, 4 or Q to quit: "
if errorlevel 255 exit /b 1
if errorlevel 5 exit /b 0
if errorlevel 4 goto unattended
if errorlevel 3 goto snapshot
if errorlevel 2 goto guest
if not errorlevel 1 exit /b 1

set "iso="
set /p "iso=Windows 11 x64 ISO path: "
if not defined iso exit /b 1
setlocal EnableDelayedExpansion
"%SystemRoot%\System32\WindowsPowerShell\v1.0\powershell.exe" -NoProfile -ExecutionPolicy Bypass -File "!vmScript!" -WindowsIso "!iso:"=!"
goto finish

:unattended
set "iso="
set /p "iso=Windows 11 x64 ISO path: "
if not defined iso exit /b 1
setlocal EnableDelayedExpansion
"%SystemRoot%\System32\WindowsPowerShell\v1.0\powershell.exe" -NoProfile -ExecutionPolicy Bypass -File "!vmScript!" -WindowsIso "!iso:"=!" -Unattended
goto finish

:guest
"%SystemRoot%\System32\WindowsPowerShell\v1.0\powershell.exe" -NoProfile -ExecutionPolicy Bypass -File "%vmScript%" -Guest
goto finish

:snapshot
"%SystemRoot%\System32\WindowsPowerShell\v1.0\powershell.exe" -NoProfile -ExecutionPolicy Bypass -File "%vmScript%" -Snapshot
goto finish

:finish
set "result=%ERRORLEVEL%"
echo.
pause
exit /b %result%

:arguments
"%SystemRoot%\System32\WindowsPowerShell\v1.0\powershell.exe" -NoProfile -ExecutionPolicy Bypass -File "%vmScript%" %*
exit /b %ERRORLEVEL%

:usage
echo setup_windows_vm.bat -WindowsIso "D:\ISO\Windows11.iso" [-VmName NAME] [-MemoryMB MB] [-Processors N] [-NoStart ^| -Unattended]
echo setup_windows_vm.bat -Guest
echo setup_windows_vm.bat -Snapshot [-VmName NAME]
echo Double-click to choose a step. See pyapp_tools\README.md for prerequisites.
exit /b 0
