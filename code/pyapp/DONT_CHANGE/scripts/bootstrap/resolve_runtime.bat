@echo off
setlocal EnableExtensions DisableDelayedExpansion
rem Gets any working uv and Python, then lets resolve_runtime.py do the real work. Called by
rem ensure_runtime.bat when the cache is missing or stale. Only batch and programs built into Windows
rem (curl, tar), because company policies often block PowerShell scripts. No parenthesized blocks with
rem paths in them: a folder such as "Program Files (x86)" would end the block early.
rem PYAPP_STAMP comes from ensure_runtime.bat (see there).
rem Batch notes for readers new to it (see B\W.bat for the basics):
rem   call :name ...  runs the "subroutine" that starts at the line ":name" until its "exit /b",
rem                   then continues after the call. %1, %2 (or %~1 without quotes) are its arguments.
rem   goto name       jumps to ":name" and does not come back.
rem   2>nul, >nul     hide error messages / normal output. "| " passes output to the next command.
rem The steps: read four settings, find a uv (or download one), find a Python 3.8+ (or let uv
rem install one), then run resolve_runtime.py with that Python, which chooses the final ones.
set "stamp=%PYAPP_STAMP%"
set "bootstrap=%~dp0"
set "pyapp=%~dp0..\..\.."
set "settings=%pyapp%\developer_settings.py"
set "generated=%pyapp%\generated"
set "temporary=%~dp0..\..\tmp"
set "user_data=%LOCALAPPDATA%"
if not defined user_data set "user_data=%USERPROFILE%\AppData\Local"
rem uv prints UTF-8, and the project may be in a folder with non-ASCII characters.
set "old_codepage="
rem Remember the current code page number (the part after ":" in chcp's output) to restore it at the end.
for /f "tokens=2 delims=:." %%C in ('chcp') do set "old_codepage=%%C"
chcp 65001 >nul
call :main
set "result=%ERRORLEVEL%"
if defined old_codepage chcp %old_codepage% >nul
exit /b %result%

:main
call :read_setting uv_install_if_missing install_mode
call :read_setting python_source python_source
call :read_setting register_python_globally visible
call :read_setting use_system_certificates system_certificates
rem Missing means True, as in resolve_runtime.py and the launcher.
if not defined visible set "visible=True"
call :find_uv
if defined boot_uv goto have_uv
if /i "%install_mode%"=="never" goto uv_not_allowed
call :download_uv
if errorlevel 1 exit /b 1
:have_uv
call :find_python
if errorlevel 1 exit /b 1
set "PYAPP_BOOT_UV=%boot_uv%"
rem A first start that stops after this line hangs in resolve_runtime.py, not in this file. That
rem file removes the line again when all is well.
echo Checking uv and Python ...
"%boot_python%" -I -S -X utf8 "%bootstrap%resolve_runtime.py" --stamp "%stamp%"
exit /b %ERRORLEVEL%

:uv_not_allowed
if defined blocked_uv goto uv_blocked
call :error "No usable uv found and uv_install_if_missing = 'never'. Install uv (winget install --id astral-sh.uv) and start again, or change the uv settings in developer_settings.py."
exit /b 1

:uv_blocked
call :error_blocked "%%blocked_uv%%"
exit /b 1

rem ---------------------------------------------------------------- settings

rem read_setting NAME VARIABLE: a top-level one-line setting; the last definition counts, as in Python.
rem How: findstr /b /r finds lines that begin (/b) with the name followed by spaces and ":" or "=";
rem "for /f" keeps the text after "=" of the last such line. Quotes are removed, and only the first
rem word is kept, so a trailing "# comment" does not end up in the value.
:read_setting
set "%~2="
set "setting_line="
for /f "tokens=1,* delims==" %%A in ('findstr /b /r /c:"%~1 *[:=]" "%settings%" 2^>nul') do set "setting_line=%%B"
if not defined setting_line exit /b 0
set "setting_line=%setting_line:"=%"
set "setting_line=%setting_line:'=%"
for /f "tokens=1 delims= " %%V in ("%setting_line%") do set "%~2=%%V"
if "%~2"=="" exit /b 0
call set "setting_value=%%%~2%%"
if "%setting_value:~0,1%"=="#" set "%~2="
exit /b 0

rem ---------------------------------------------------------------- uv

rem Tries the places uv is usually installed, in this order: this project's own copy, PATH, uv's
rem standard install folders, the copy the launcher downloaded earlier. The first that runs wins.
:find_uv
set "boot_uv="
set "blocked_uv="
call :try_uv "%%generated%%\uv\uv.exe"
for /f "delims=" %%U in ('where uv.exe 2^>nul') do call :try_uv "%%U"
if defined UV_INSTALL_DIR call :try_uv "%%UV_INSTALL_DIR%%\uv.exe"
if defined XDG_BIN_HOME call :try_uv "%%XDG_BIN_HOME%%\uv.exe"
call :try_uv "%%USERPROFILE%%\.local\bin\uv.exe"
call :try_uv "%%USERPROFILE%%\.cargo\bin\uv.exe"
call :try_uv "%%user_data%%\PyApp-Template\uv\uv.exe"
exit /b 0

rem try_uv PATH: uses PATH if nothing was found yet, the file exists and "uv --version" runs. A uv that
rem exists but does not run was blocked by Windows or an antivirus: remembered to explain that later.
:try_uv
if defined boot_uv exit /b 0
if not exist "%~1" exit /b 0
"%~1" --version >nul 2>&1
if errorlevel 1 set "blocked_uv=%~1"
if not errorlevel 1 set "boot_uv=%~1"
exit /b 0

rem Downloads uv from its official GitHub releases with curl (built into Windows 10 1803+), checks the
rem download against the published SHA-256 checksum (a fingerprint of the file) and unpacks it with tar.
rem PROCESSOR_ARCHITECTURE tells which build fits this PC (normal 64-bit Intel/AMD, ARM, or 32-bit).
:download_uv
set "curl=%SystemRoot%\System32\curl.exe"
set "tar=%SystemRoot%\System32\tar.exe"
if not exist "%curl%" goto no_tools
if not exist "%tar%" goto no_tools
set "architecture=%PROCESSOR_ARCHITECTURE%"
if defined PROCESSOR_ARCHITEW6432 set "architecture=%PROCESSOR_ARCHITEW6432%"
set "target="
if /i "%architecture%"=="AMD64" set "target=x86_64-pc-windows-msvc"
if /i "%architecture%"=="ARM64" set "target=aarch64-pc-windows-msvc"
if /i "%architecture%"=="x86" set "target=i686-pc-windows-msvc"
if not defined target goto unknown_architecture
rem A folder of its own for this run: two first starts at the same time must not download,
rem check and unpack into the same folder. resolve_runtime.py removes it when done.
mkdir "%user_data%\PyApp-Template" 2>nul
set "boot_tries=0"
:new_boot_dir
set /a boot_tries+=1
if %boot_tries% gtr 20 goto no_boot_dir
rem %RANDOM% is a random number from 0 to 32767; two of them make a folder name nobody else uses.
set "boot_dir=%user_data%\PyApp-Template\uv-bootstrap-%RANDOM%%RANDOM%"
if exist "%boot_dir%" goto new_boot_dir
mkdir "%boot_dir%" 2>nul
if errorlevel 1 goto new_boot_dir
set "archive=uv-%target%.zip"
set "url=https://github.com/astral-sh/uv/releases/latest/download/%archive%"
echo Downloading uv ...
call :fetch 300 "%%archive%%" "%%url%%"
if errorlevel 1 goto download_failed
call :fetch 60 "%%archive%%.sha256" "%%url%%.sha256"
if errorlevel 1 goto download_failed
set "expected="
for /f "usebackq tokens=1" %%H in ("%boot_dir%\%archive%.sha256") do if not defined expected set "expected=%%H"
rem One cmdlet, not a script: this works under script-blocking policies and in Constrained Language Mode.
set "PYAPP_HASH_FILE=%boot_dir%\%archive%"
set "actual="
for /f "usebackq delims=" %%H in (`powershell.exe -NoLogo -NoProfile -NonInteractive -Command "(Get-FileHash -LiteralPath $env:PYAPP_HASH_FILE -Algorithm SHA256).Hash" 2^>nul`) do if not defined actual set "actual=%%H"
rem Only if PowerShell itself is blocked: there is no other way to check a file with Windows' own tools.
if not defined actual for /f "skip=1 delims=" %%H in ('certutil.exe -hashfile "%boot_dir%\%archive%" SHA256 2^>nul') do if not defined actual set "actual=%%H"
if not defined actual goto cannot_check
set "actual=%actual: =%"
if /i not "%expected%"=="%actual%" goto checksum_failed
"%tar%" -xf "%boot_dir%\%archive%" -C "%boot_dir%"
if errorlevel 1 goto unpack_failed
rem Only uv.exe and its siblings stay: the archive would be copied into a local uv folder.
del /f /q "%boot_dir%\%archive%" "%boot_dir%\%archive%.sha256" 2>nul
set "boot_uv=%boot_dir%\uv.exe"
"%boot_uv%" --version >nul 2>&1
if not errorlevel 1 exit /b 0
call :error_blocked "%%boot_uv%%"
set "boot_uv="
exit /b 1

rem fetch SECONDS FILE URL: downloads into boot_dir. Windows' curl also asks whether the server's certificate
rem was withdrawn. The certificates of company proxies often name nowhere to ask (error 35); then the second
rem try accepts a missing answer, as browsers do. Everything else about the certificate is still checked.
:fetch
set "curl_options=--fail --location --silent --show-error --proto "=https" --tlsv1.2 --retry 2 --connect-timeout 30 --max-time %~1"
"%curl%" %curl_options% -o "%boot_dir%\%~2" "%~3" 2>"%boot_dir%\curl.txt"
if not errorlevel 1 goto fetched
if errorlevel 36 goto fetch_failed
if not errorlevel 35 goto fetch_failed
"%curl%" %curl_options% --ssl-revoke-best-effort -o "%boot_dir%\%~2" "%~3" 2>nul
if errorlevel 1 goto fetch_failed
:fetched
del /f /q "%boot_dir%\curl.txt" 2>nul
exit /b 0
:fetch_failed
type "%boot_dir%\curl.txt"
exit /b 1

:no_tools
call :error "curl.exe or tar.exe is missing from Windows (they are part of Windows 10 version 1803 and newer). Install uv yourself (winget install --id astral-sh.uv) and start again, or copy a folder made with the make_self_contained dev tool to this PC."
exit /b 1

:unknown_architecture
call :error "Unsupported Windows architecture '%%architecture%%' for uv."
exit /b 1

:download_failed
call :error "Could not download uv from github.com. A firewall or proxy may block it. Set HTTPS_PROXY if your company uses a proxy, ask your IT department to allow github.com, or copy a folder made with the make_self_contained dev tool to this PC."
exit /b 1

:cannot_check
call :error "The uv download could not be checked: both PowerShell and certutil are blocked on this PC. Install uv yourself (winget install --id astral-sh.uv) and start again, or copy a folder made with the make_self_contained dev tool to this PC."
exit /b 1

:checksum_failed
call :error "The downloaded uv archive does not match its published SHA-256 checksum."
exit /b 1

:no_boot_dir
call :error "Could not create a folder for the uv download in '%%user_data%%\PyApp-Template'."
exit /b 1

:unpack_failed
call :error "Could not unpack the uv download."
exit /b 1

rem ---------------------------------------------------------------- a Python to run resolve_runtime.py

rem The UV_* variables below may be set by the user's own uv setup. Clearing or setting them here
rem makes uv behave the same on every PC; they only affect this batch run, thanks to setlocal.
:find_python
set "UV_PYTHON="
set "UV_PROJECT="
set "UV_PROJECT_ENVIRONMENT="
set "UV_WORKING_DIR="
set "UV_MANAGED_PYTHON="
set "UV_NO_MANAGED_PYTHON="
set "VIRTUAL_ENV="
rem A user's UV_OFFLINE etc. would break the install below; resolve_runtime.py removes the same.
set "UV_NO_SYNC="
set "UV_FROZEN="
set "UV_LOCKED="
set "UV_OFFLINE="
set "UV_PYTHON_PREFERENCE="
set "UV_PYTHON_DOWNLOADS=automatic"
if /i "%system_certificates%"=="True" set "UV_SYSTEM_CERTS=1"
set "UV_PYTHON_INSTALL_DIR="
set "UV_PYTHON_INSTALL_BIN=0"
set "UV_PYTHON_INSTALL_REGISTRY=0"
if /i "%visible%"=="True" set "UV_PYTHON_INSTALL_BIN=1"
if /i "%visible%"=="True" set "UV_PYTHON_INSTALL_REGISTRY=1"
if /i "%python_source%"=="local" set "UV_PYTHON_INSTALL_DIR=%generated%\pythons"
if /i "%python_source%"=="local" set "UV_MANAGED_PYTHON=1"
if /i "%python_source%"=="local" set "UV_PYTHON_INSTALL_BIN=0"
if /i "%python_source%"=="local" set "UV_PYTHON_INSTALL_REGISTRY=0"
if /i "%python_source%"=="system" set "UV_PYTHON_PREFERENCE=only-system"
if /i "%python_source%"=="system" set "UV_PYTHON_DOWNLOADS=never"
if not exist "%temporary%\" mkdir "%temporary%" 2>nul
set "found_file=%temporary%\bootstrap_python.txt"
rem Outside the project: uv would otherwise discover the project's own environment.
rem pushd changes to a folder and remembers the old one; popd (further down) goes back.
pushd "%TEMP%" 2>nul
call :query_python
if defined boot_python goto python_found
if /i "%python_source%"=="system" goto no_system_python
set "request="
if exist "%generated%\.python-version" for /f "usebackq eol=# delims=" %%V in ("%generated%\.python-version") do if not defined request set "request=%%V"
if not defined request call :read_setting python_version request
call :drop_version_range
rem Quoted: a request such as >=3.12 would otherwise redirect the output to a file "=3.12".
if not defined request goto install_default_python
echo Installing Python "%request%" with uv ...
"%boot_uv%" python install "%request%"
if errorlevel 1 goto python_install_failed
goto python_installed
:install_default_python
echo Installing Python with uv ...
"%boot_uv%" python install
if errorlevel 1 goto python_install_failed
:python_installed
call :query_python
if not defined boot_python goto python_install_failed
:python_found
popd
"%boot_python%" -I -S -c "" >nul 2>&1
if not errorlevel 1 exit /b 0
call :error_blocked "%%boot_python%%"
exit /b 1

rem drop_version_range: a range such as 3.12-3.14 is not a uv request. resolve_runtime.py converts it;
rem this stage only needs some Python 3.8+ to run it, so it lets uv install its default (the newest).
rem A request that starts with a letter (cpython-3.12-windows-...) is a uv download key, not a range.
:drop_version_range
if not defined request exit /b 0
if "%request:-=%"=="%request%" exit /b 0
set "first_character=%request:~0,1%"
for %%D in (0 1 2 3 4 5 6 7 8 9) do if "%first_character%"=="%%D" set "request="
exit /b 0

rem Asks uv for an installed Python 3.8 or newer and reads the path it prints from a temporary file.
:query_python
set "boot_python="
"%boot_uv%" python find --no-project ">=3.8" >"%found_file%" 2>nul
if errorlevel 1 exit /b 0
set /p boot_python=<"%found_file%"
del "%found_file%" 2>nul
exit /b 0

:no_system_python
popd
call :error "python_source is 'system', but no Python 3.8 or newer is installed on this PC. Install one, or change python_source in developer_settings.py."
exit /b 1

:python_install_failed
popd
call :error "uv could not install Python '%%request%%'. A firewall or proxy may block the download from github.com. Ask your IT department to allow it, use a Python they installed with python_source = 'system', or copy a folder made with the make_self_contained dev tool to this PC."
exit /b 1

rem ---------------------------------------------------------------- messages

rem Prints a message framed by empty lines ("echo." prints an empty line).
:error
set "message=%~1"
rem Through delayed expansion: a path with & in it would otherwise end the echo command.
setlocal EnableDelayedExpansion
echo.
echo  ERROR  !message!
echo.
endlocal
exit /b 0

:error_blocked
call :error "Windows refused to start %~1. A company policy (AppLocker, Windows Defender Application Control) or an antivirus program may block programs in this folder. Ask your IT department to allow it or to name a folder where programs may run: a copy of the project made with the make_self_contained dev tool works there with its own uv and Python."
exit /b 0
