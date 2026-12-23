@echo off
rem Runs as the signed-in user in a disposable guest of test_company_windows.py, which reads the results.
setlocal EnableExtensions DisableDelayedExpansion
set "input=\\VBOXSVR\PyAppInput"
set "output=\\VBOXSVR\PyAppOutput"
set "project=%USERPROFILE%\Documents\Company app"
set "data=%USERPROFILE%\Documents\Company app data"
set "portable=C:\Company Apps\Portable app"
set "PYAPP_ENTRYPOINT_NO_PAUSE=1"
rem Explorer, which started this, may not know the new variable yet.
set "environment=HKLM\SYSTEM\CurrentControlSet\Control\Session Manager\Environment"
for /f "tokens=2,*" %%A in ('reg.exe query "%environment%" /v HTTPS_PROXY') do set "HTTPS_PROXY=%%B"
ver >"%output%\bootstrap.log"
echo Testing PyApp-Template on a PC with company policies ...
for %%S in (policy create setup start crash portable blocked allowed) do call :check %%S
copy /y "%input%\digest.txt" "%output%\passed.txt" >nul
>"%output%\result.tmp" echo 0
ren "%output%\result.tmp" done
exit /b 0

rem Each step writes its output to STEP.txt and its exit code to results.txt.
:check
echo %1
call :%1 <nul >"%output%\%1.txt" 2>&1
set "result=%errorlevel%"
>>"%output%\results.txt" echo %1 %result%
exit /b 0

rem The rules and the proxy are really in force. (ping waits: timeout needs a keyboard.)
:policy
for /l %%i in (1,1,60) do (
    powershell.exe -NoProfile -NonInteractive -Command "$ExecutionContext.SessionState.LanguageMode" | findstr.exe /x ConstrainedLanguage && goto no_direct_internet
    ping.exe -n 3 127.0.0.1 >nul
)
exit /b 1
:no_direct_internet
curl.exe --noproxy * --silent --show-error --max-time 10 --output NUL https://github.com && exit /b 1
exit /b 0

rem A new app from the launcher ZIP, as a person without administrator rights makes it.
:create
mkdir "%project%" && cd /d "%project%" || exit /b 1
tar.exe -xf "%input%\package.zip" || exit /b 1
call "DONT_CHANGE\Create missing project files.cmd"
exit /b %errorlevel%

rem Downloads uv, Python and a package through the proxy.
:setup
cd /d "%project%" || exit /b 1
>>code\pyapp\developer_settings.py echo packages = "iniconfig"
>>code\pyapp\developer_settings.py echo on_failure = ["notify"]
>>code\pyapp\developer_settings.py echo user_data_folder = "Company app data"
copy /y "%input%\app.py" code\main.py || exit /b 1
call "Setup - run first and after folder move.cmd"
exit /b %errorlevel%

rem The shortcut starts the app, which writes app.txt.
:start
cd /d "%project%" || exit /b 1
:start_here
del "%output%\app.txt" 2>nul
start "" "PyApp-Template (No-Terminal).lnk"
for /l %%i in (1,1,60) do (
    if exist "%output%\app.txt" goto started
    ping.exe -n 3 127.0.0.1 >nul
)
exit /b 1
:started
type "%output%\app.txt"
exit /b 0

rem An error in the app. Wait for its report in the installed app data folder.
:crash
cd /d "%project%" || exit /b 1
set "COMPANY_TEST_ERROR=1"
start "" "PyApp-Template (No-Terminal).lnk"
set "COMPANY_TEST_ERROR="
for /l %%i in (1,1,60) do (
    for %%L in ("%data%\crash logs\crash_log_*.txt") do if exist "%%~fL" (
        findstr.exe /c:"an error on purpose" "%%~fL" 2>nul && (
            echo "%%~fL"
            exit /b 0
        )
    )
    ping.exe -n 3 127.0.0.1 >nul
)
exit /b 1

rem A copy with its own uv and Python in a folder where the company will allow programs.
:portable
xcopy.exe /e /i /q /h "%project%" "%portable%" || exit /b 1
cd /d "%portable%" || exit /b 1
echo y| call code\pyapp\DONT_CHANGE\B\run.bat dev make-self-contained
exit /b %errorlevel%

rem From here on programs may run only in "Company Apps". Waits until Windows refuses one elsewhere (1260).
:blocked
>"%output%\programs.wanted" echo 1
copy /y "%SystemRoot%\System32\where.exe" "%TEMP%\other_program.exe" >nul
for /l %%i in (1,1,60) do (
    "%TEMP%\other_program.exe" cmd.exe >nul 2>&1
    if errorlevel 1260 goto refused
    ping.exe -n 3 127.0.0.1 >nul
)
echo The rules for programs are not in force.
exit /b 0
:refused
cd /d "%project%" || exit /b 0
call "Setup - run first and after folder move.cmd"
exit /b %errorlevel%

:allowed
cd /d "%portable%" || exit /b 1
call "Setup - run first and after folder move.cmd" || exit /b 1
goto start_here
