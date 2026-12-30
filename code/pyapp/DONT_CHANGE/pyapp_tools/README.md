# Launcher development tools

Tools for working on the launcher in `code/pyapp/DONT_CHANGE`: checks, measurements, releases
and the template's own Git hooks. Apps use only a few of them through the launcher: the dev tools
`check-ruff` / `check-pyrefly` (`src/check_app.py`), the app Git hooks of the `git_hooks` setting
(`src/run_app_hooks.py`, `src/check_git_leaks.py`, `src/check_staged_ruff.py`) and the `"leaks"`
and `"checks"` GitHub Actions. Without those, the folder can be deleted.

The `.bat` files are sorted into `checks`, `inspect`, `maintain` and `tests`. Double-click one, or run it
from a terminal with arguments. Each one uses the Python the launcher has already set up. When it
finishes, press Enter to run it again with the same arguments, or close the window. The `.bat`
files pass their arguments to the underlying tool. The terminal title shows the filename you launched,
including when an alias forwards to another batch.

- [`checks`: tests and checks](#checks-tests-and-checks)
- [Clean Windows 11](#clean-windows-11)
- [`inspect`: measurements and previews](#inspect-measurements-and-previews)
- [`maintain`: releases, data and Git settings](#maintain-releases-data-and-git-settings)
- [The template's Git hooks](#the-templates-git-hooks)
- [Optional app checks on main](#optional-app-checks-on-main)
- [GitHub Actions](#github-actions)
- [`cli`: the command pyapp-template](cli/README.md)

## Faster development pushes

For a single branch update outside main, the template hook runs static checks and seven
launcher smoke tests covering the entrypoint, settings, project files and wrapper.
Run `tests\run_all.bat --smoke` to see the individual tests. Pushes to main, tags, mixed
destinations and uncertain input keep the full regular suite. Markdown-only skips still apply.
Set `$env:PYAPP_DEV_PUSH_TESTS = "full"` in PowerShell to run the full suite on development
pushes too. Use `Remove-Item Env:PYAPP_DEV_PUSH_TESTS` to restore the default.
This setting is independent of an app's `test_runs`.

Use `tests\run_all.bat -j 4 --timings` to include process startup in each test file's elapsed
time. Parallel files overlap, so the sum of those times can exceed the total.

## `checks`: tests and checks

Groups first; `single` holds each check on its own. The launcher's regression tests themselves
are in [`tests/`](tests/README.md): `tests/run_all.bat [groups or files]` runs all of them or the
groups and files you name, `tests/run_<group>.bat` one group (`app`, `setup`, `browser`, `git`,
`tools`, `files`, `slow`; `slow` sets `PYAPP_SLOW_TESTS=1`).

| Batch | What it runs |
| --- | --- |
| `checks/check_all.bat` | [Full release checks](#full-release-checks) with an HTML report. Includes the [Windows 11 guests](#clean-windows-11) and all compilation presets. The `link - check_all.cmd` shortcut runs the same command. |
| `checks/check_quick.bat` | Always runs `check_static` and the launcher tests, in parallel (about a minute). |
| `checks/check_static.bat` | No tests: the leak check, the changelog check, the repository check and `verify_launcher` (seconds). |
| `checks/check_all_allow_warnings.bat` | Runs `check_all.bat --allow-warnings`. Pyrefly warnings are shown and allowed. Errors, tool failures and Ruff findings still fail the run. |
| `checks/check_slow.bat` | The `slow` test group, `test_all_pythons`, `test_fresh_clone`, `check_path_lengths` (fails when the project folder path could grow by fewer than 40 characters), `test_browser_page`, `test_toolkit`, the app's own tests in `code/tests` and `test_linux` (minutes, internet). |
| `checks/check_compile.bat` | `test_compilation_presets`: a build of every compilation preset (Nuitka or PyInstaller) (minutes per preset). Then `test_compiled_app`. |
| `checks/single/check_git_leaks.bat [--no-history]` | Looks for secrets (token formats, private keys, passwords in code, secret files) and personal data (home folder paths, email addresses, machine files) in the files Git would publish and in every commit. Secrets are masked; exits nonzero if any are found. Put `leak-check: ignore` on a line to accept it. It finds common formats and cannot prove that a repository is clean. |
| `checks/single/check_repository.bat [--max-mb 5] [--why PATH] [--ignored]` | Finds what breaks clones, other PCs or Windows: tracked files that `.gitignore` says to ignore, `!` exceptions in `.gitignore` files that do not take effect, mixed line endings (fix: `git add --renormalize .`), paths that differ only in letter case, names Windows cannot use, paths too long for Windows, large files, tracked caches and environments, nested Git repositories. `--why PATH` shows which `.gitignore` line decides a path (also an exception that keeps it); `--ignored` lists the ignored files and folders by size, i.e. what stays on this PC. Read-only. Secrets are `check_git_leaks.bat`'s job. |
| `checks/single/verify_launcher.bat [--fix] [--allow-warnings] [--latest]` | Runs Ruff lint (including pathlib `PTH` and security `S` checks), Ruff format, strict Pyrefly and a search for functions that Python 3.8 does not have (an older mypy, through uv) on `DONT_CHANGE`, targeting Python 3.8 with its own `ruff.toml` and `pyrefly.toml`. Pyrefly warnings are shown and fail by default. Pass `--allow-warnings` to allow a warnings-only run, including through `check_all.bat`, `check_quick.bat`, and `check_static.bat`. `--fix` applies safe Ruff fixes and formatting first; `--unsafe-fixes` also applies Ruff's unsafe ones. Needs Ruff and Pyrefly (at least 1.5.0) on PATH, or `uvx`. Use `--latest` with uv for a fresh isolated resolution. |
| `checks/single/coverage_report.bat [groups or files]` | Shows which lines of `scripts/` the regression tests run, lowest first. For information only: no check depends on it. uv adds coverage for the run. |
| `checks/single/test_all_pythons.bat [versions] [--pattern]` | Runs the regression tests on Python 3.8, the template's configured Python and the newest stable Python, or on the versions you name. `check_all` runs it with colored output (`FORCE_COLOR=1`), as GitHub does. The Pythons are kept in your temporary folder. |
| `checks/single/test_clean_windows.bat [ZIP] [--vm NAME] [--steps CHECKS] [--timeout SECONDS]` | Test a trusted launcher ZIP or a temporary build of the tracked launcher files in a disposable Windows 11 VM, and a Windows 10 one if it is set up. [Setup and evidence](#clean-windows-11). |
| `checks/single/test_company_windows.bat [ZIP] [--timeout SECONDS] [--evidence FOLDER]` | Uses the launcher in a disposable Windows 10 VM set up like a company's PC: downloads only through a proxy with the company's certificate, restricted PowerShell, blocked programs. [Details](#company-policies). |
| `checks/single/test_fresh_clone.bat [--timeout] [--keep]` | Clones the current commit into a temporary folder with spaces in its path, runs Setup, starts the launcher without a terminal and runs a dev tool, which finds files missing from Git. Then smoke tests: the log without a terminal (prints and native output), a Python error (crash log), a hard interpreter crash (crash log, last output kept), a start without internet, a start after moving the folder, a start from a network path (`\\localhost\C$`, when this account may open it), and Setup updating the shortcuts for the new place. Only committed files are tested, and it lists what isn't committed. `main.py` in the clone is replaced by a probe, and Setup there leaves your Start Menu and Desktop alone. Not covered: a missing package, whose recovery menu waits for an answer. |
| `checks/single/test_new_app.bat [--keep] [--linux]` | Does what the first push of a new app does on GitHub: makes an app from the current commit in a temporary folder, runs Setup, commits with the app's Git hooks and runs the commands of the app checks workflow in a fresh checkout (environment, Ruff, Pyrefly, example tests). On Linux, and with `--linux` in WSL, it runs the leak check workflow instead. GitHub and `check_all` run both for the template. Only committed files are tested. |
| `checks/single/test_update.bat [--keep]` | Installs the last released version (newest `vX.Y.Z` tag; the current commit while there is none), runs Setup, starts the app, then lets that version's own `update-launcher` install the current launcher. The user's files must stay unchanged, and Setup, the shortcuts and the app must still work. Then `update-app` installs a second version of the app and goes back. Only committed files are tested. |
| `checks/single/check_workflows.bat` | Checks the syntax of the template's GitHub workflows and of the ones for apps (`data/workflows`) with actionlint, which uv downloads the first time. |
| `checks/single/check_path_lengths.bat [count] [--headroom 40] [--report]` | Checks every path against the Windows limit (files 259 characters, folders 247): the existing ones, also ignored ones such as `.venv`, and the ones that appear later: `__pycache__` files, this PC's log and crash log, a run folder, `update-launcher`'s download and backup of `DONT_CHANGE`, and every compilation preset's build (an estimate from the installed packages). Fails when a path is too long or the project folder path could grow by fewer than `--headroom` characters. With a folder argument it scans that folder only. |
| `checks/single/test_browser_page.bat` | Runs the browser terminal page's tests (`browser_terminal/tests/test_web.cjs`) with Node.js. The regression tests skip them without Node.js; here a missing Node.js is a failure. |
| `checks/single/test_toolkit.bat` | Runs the tests of `toolkit/` and `tests/qt` (the launcher's saved state with real windows, the starter app of the toolkit's README) on Python 3.8 and 3.13 and Pyrefly, with PySide6 and pytest from uv for this run only. GitHub runs it too. |
| `checks/single/test_linux.bat [--distribution Ubuntu] [--no-build]` | Runs the Linux tests of the fallback start, every `pyapp_api` function and the user's data folder in WSL, then runs `sh "Start without launcher --LINUX.sh"` from a copy in Linux's file system with a probe as `main.py` (Linux's Python, the settings' arguments and variables), then builds and runs a probe with the `compile-linux` worker. `--no-build` skips only the build and its probe. On Linux itself, run `python3 test_linux.py --no-build`, as GitHub does. Missing WSL, `python3` or required build tools fail the check. Use `setup-linux` to install them. About a minute; the first build downloads uv, Python and Nuitka into Linux. |
| `checks/single/test_compilation_presets.bat [presets] [--keep]` | Builds and launches the Tk example for `nuitka-exe` and `pyinstaller-exe` and a probe for the other Windows presets. For browser presets it loads the bundled page assets and sends input over the terminal connection. Builds use a temporary folder. With `--keep`, builds are saved to `code/pyapp/compilation/output/preset-test`. Nuitka may download a C compiler on the first run. |
| `checks/single/test_compiled_app.bat [pyinstaller] [nuitka]` | Builds a single `.exe` with each compiler and uses everything compiled apps get from the launcher, without Python and uv on PATH: version details, modules loaded by name, worker processes, the log, license texts, installing and deleting a package, the messages after a Python error and after a crash, and uninstalling. Its windows open on a [hidden desktop](#windows-during-the-tests) and are answered there. Its files are removed afterwards, also from the Recycle Bin. Needs the internet. |

## Full release checks

Run `checks\check_all.bat` in the template. The console prints the path to
`%TEMP%\pyapp-checks-*\index.html`. Keep the whole directory together for the linked
logs, screenshots and `results.json`. To choose another empty directory, pass
`--report-dir "D:\Reports\Candidate"`. Review local paths and screenshots before sharing.

| Stage | What it checks |
| --- | --- |
| Quick | Outgoing commits, changelog on main, repository, project file copy, installed Ruff and Pyrefly or uv fallback, launcher regressions |
| History | The leak check over every commit on every branch and tag: the quick check reads only outgoing commits, a release publishes all of them. |
| Latest tools | Fresh isolated Ruff and Pyrefly via uv. The monthly GitHub workflow runs `verify_launcher.py --latest` too. |
| Candidate | Exact ZIP contents against tracked working files. The real updater extracts and swaps the launcher in a customized fixture, encounters a Windows sharing violation, retries and rolls back. Checks app code, settings, dependencies, lock file, icon and a read-only ZIP destination. |
| Documentation | Pastes the settings examples of the README and `MANUAL.md` into `developer_settings.py` and validates the result, as a start does. Checks that the guide names only existing developer commands. |
| Workflows | The syntax of the template's and the apps' GitHub workflow files (actionlint) |
| App checks | Run `dev check-ruff-pyrefly` with the app's own lint, format and type rules. App Pyrefly warnings remain informational. |
| Slow | Real downloads, supported Python checks, a fresh clone of HEAD, path lengths, Node.js browser tests, the app's tests and Linux in WSL (shell tests, fallback start and build) |
| New app and update | The first push of a new app with its GitHub checks; an update from the last release with that version's own updater |
| Windows | Two disposable clones of the same powered-off Windows 11 snapshot, and of the Windows 10 one if it is set up, described below. Then a Windows 10 clone with [company policies](#company-policies) |
| Compilation | Builds and launches each preset, including the example GUI and its buttons with both compilers; then uses what compiled apps get from the launcher (logs, crash messages, packages, uninstalling) |

Full runs require every step. Exit 0 means success, 1 means a failure, and 2 means
that checks were left out and the others passed (`--skip-clean-windows`, or `--failed` after a change of the code). Quick runs and Git hooks
keep their existing behavior if the checkers are missing. Run the full suite from a clean
commit for release evidence. Untracked files are absent from both the ZIP and fresh clone.

If the system temporary drive has less than 8 GiB free and the launcher drive has at
least 8 GiB, the default report, disposable Windows clones, and compilation work in
`check_all` and `check_compile` use the launcher's ignored `tmp` folder. An explicit
`--report-dir` still decides where evidence goes. Full checks start Windows before
the WSL build to reduce memory pressure. A failed boot saves the guest's `VBox.log`
when available.

The Python check repairs missing interpreters in its private temporary cache and
reports uv errors per version. It runs up to four test files at once per interpreter.
Preset tests default to two simultaneous Nuitka compiler jobs and remove each build
after testing it unless you use `--keep`. After a compiler's first build two run at once. A failed version, build or compiler setup
still fails the check, but independent versions and builds continue.

`check_all` and `check_slow` first run the quick checks one after the other. Then the long ones run side
by side: as many as fit into the free memory (3 GB stay free) and the processors. Their output is
in the logs; the window shows what starts and ends. Use `--one-at-a-time` to run them one after the
other.

On GitHub, the run's summary page shows the result on each Python, the failed tests with their
reasons and which other check failed (`src/_github_summary.py`).

### Repeat only what failed

`checks\check_all.bat --failed` continues the last report, `--failed "D:\Reports\Candidate"` another one. It writes a
new report and works for `check_slow.bat`, too.

| Since that report | What runs | Result |
| --- | --- | --- |
| Nothing changed: same commit, same uncommitted changes | The checks that failed or did not run. Passed results and their logs are taken over and marked "earlier run". Of the Windows VMs only the failed ones run. | A complete run |
| The code changed | The same checks. The others are listed as "not repeated". | Exit code 2, incomplete. `--failed` again then runs the others. |

Results are not taken over if the code changed while the checks ran, or if Pyrefly warnings were allowed then and are not
now.

### Windows Defender blocks a test program

Windows Defender sometimes takes the unsigned programs of the compilation checks for a virus. Such a check is listed as
"blocked by Windows Defender" with the name of the alarm, not as "failed". It is not passed either, because the rest of it
did not run: repeat it with `--failed`.

### Using the PC during the checks

The tests, `check_all`, `test_compilation_presets` and `test_compiled_app` run with low priority on half of
the processors (`src/_background.py`), and so does everything they start. The virtual machines get a low priority, too.
Your other programs therefore go first. The checks take longer that way; set `PYAPP_CHECKS_FULL_SPEED=1` to use the
whole PC when nobody needs it. This does not limit the virus scanner, which reads every file that the checks create.

The PC stays awake during these checks and the tests in virtual machines; the display may turn off. Closing the lid
can still put a notebook to sleep. A click into their console window does not pause them. To select text there, use
**Edit > Mark** in the menu of its title bar.

### Windows during the tests

The regression tests, `test_compiled_app`, `test_compilation_presets` and `test_fresh_clone` open their
windows on a separate Windows desktop that nobody sees (`src/_hidden_desktop.py`), so you can keep working.
That desktop has no taskbar. Two test files need one and therefore use yours: one of them shows a small
console window for a few seconds. Sounds and notifications still reach you. To watch the
windows, set `PYAPP_TEST_VISIBLE_WINDOWS=1`; `test_compiled_app` then also checks that a window really
disappears into the tray, so leave the PC alone meanwhile.

### How long it takes

Every check shows its usual time when it starts, and so does the report. The numbers are in
`src/_durations.py`; correct them there when they no longer fit.

| Run | Usually |
| --- | --- |
| `check_static` | A few seconds |
| `check_quick`, all launcher tests in parallel | 1-2 min |
| `check_slow` | 3-10 min |
| `check_compile` | 5-35 min (Nuitka's cache makes repeated runs faster) |
| Windows guests | 20-50 min |
| `check_all` | 30-70 min, mostly the Windows guests |

## Clean Windows 11

Both `checks\check_all.bat` and `checks\check_all_allow_warnings.bat` run this test. Missing
VirtualBox, a missing snapshot or a timeout fails the check. For development on a PC without
a VM, use `checks\check_all.bat --skip-clean-windows`. Quick checks and Git hooks never start a VM.

### A new PC

Double-click [setup_test_pc.bat](maintain/setup_test_pc.bat). It lists what the checks need and what is missing,
asks once, and installs Git, uv, Node.js, VirtualBox, Linux in WSL with the programs its tests use, and the Windows 11
and Windows 10 VMs. You still have to:

- choose Yes whenever Windows asks whether a program may change the PC,
- restart Windows once for WSL,
- switch on virtualization in the PC's firmware if it is off.

When it needs you, it stops at "YOUR TURN" with numbered steps. Afterwards open it again: it continues where it
stopped. The VMs take about an hour each and 43 GB of disk space each.

| Option | What it does |
| --- | --- |
| `-Check` | Only shows what is ready and what is missing. |
| `-SkipVms` | Everything but VirtualBox and the Windows VMs. |
| `-VmFolder "E:\VMs"` | Creates the VMs in this folder instead of VirtualBox's own. |

### Prepare the guest once

On a new Windows host, double-click [setup_windows_vm.bat](maintain/setup_windows_vm.bat)
for the setup menu or pass arguments from a terminal.
Install VirtualBox 7.2 and enable hardware virtualization first. The script downloads Microsoft's 90-day trial of
Windows 11 unless you pass an ISO with `-WindowsIso`; it creates the VM and its storage, attaches both DVDs, and prepares a
read-only share containing the guest setup files. The batch launcher runs the PowerShell
implementation in `src/`. The three files are copied together for guest setup. Run it
from the repository root:

```powershell
$vmSetup = '.\code\pyapp\DONT_CHANGE\pyapp_tools\maintain\setup_windows_vm.bat'
& $vmSetup -WindowsIso 'D:\ISO\Windows11.iso'
```

1. Complete Windows Setup in the VM with a throwaway local administrator account.
   Install Guest Additions from the second DVD and reboot. If the graphics driver
   freezes this guest, reboot and retry the amd64 installer with
   `VBoxWindowsAdditions-amd64.exe /S /no_videodrv`, then reboot again.
2. In the guest, copy all three setup files from the auto-mounted `PyAppSetup`
   drive (normally `Z:\`) into the same local folder. You can also open
   `\\VBOXSVR\PyAppSetup`. Open PowerShell as administrator in the local folder:

   ```powershell
   .\setup_windows_vm.bat -Guest
   ```

   This creates the standard test account, configures automatic sign-in with a generated
   guest-only password and installs the startup script. Restart, let the new user reach
   the desktop, then finish the default browser's first-run prompts and confirm that the
   desktop stays unlocked. The password is stored in the guest's Winlogon registry, so
   use this VM only for disposable tests.
3. Back on the host, with the test account signed in, run:

   ```powershell
   & $vmSetup -Snapshot
   .\code\pyapp\DONT_CHANGE\pyapp_tools\checks\single\test_clean_windows.bat
   ```

   The script shuts down Windows, ejects both DVDs, removes the setup share and saves
   `Automated-Testing`. If that snapshot already exists, rename it in VirtualBox first
   to keep a backup. Pass the same `-VmName` in both host commands if you use another
   VM name, and run the test with `--vm NAME`.

#### Windows 10

Run `maintain\setup_windows_vm.bat` and choose 5. It downloads Windows 10 Enterprise 22H2 (90-day trial, 5.2 GB)
from Microsoft, creates the VM `PyApp-Windows10`, installs it without anyone at the VM, saves the
`Automated-Testing` snapshot and deletes the download. This needs 43 GB of free disk space and takes about an hour.

```powershell
& $vmSetup -Windows10 -Unattended                              # everything, on VirtualBox's own drive
& $vmSetup -Windows10 -Unattended -VmFolder 'E:\VMs'           # on another drive
& $vmSetup -Windows10 -Unattended -WindowsIso 'D:\Windows10.iso'  # with your own ISO
```

As soon as the VM exists, `test_clean_windows.bat`, the full checks and releases test Windows 10 after
Windows 11. Test only Windows 10 with `checks\single\test_clean_windows.bat --vm PyApp-Windows10`.

The trial ends after 90 days; Windows then switches itself off after an hour, which is longer than a test. If it
gets in the way, delete the VM in VirtualBox and choose 5 again, or use an ISO from
<https://www.microsoft.com/software-download/windows10ISO>. That page offers the ISO only to browsers that do not
report Windows; on Windows it gives the Media Creation Tool, which can also save an ISO.

#### Manual setup


This takes about an hour, mostly for the Windows installation. The test needs the exact names
`PyApp-Windows11` (the VM) and `Automated-Testing` (the snapshot); `--vm NAME` picks another VM.

**Without anyone at the VM:** after step 1, run `maintain\setup_windows_vm.bat` and choose 4
(or `setup_windows_vm.bat -WindowsIso "D:\ISO\Windows11.iso" -Unattended`). Without an ISO path it downloads
Windows 11 Enterprise (90-day trial) from Microsoft. VirtualBox's unattended
install creates the VM and the administrator `tester` (its password is in `tester-password.txt` in the
VM's folder) and installs the Guest Additions. At the next start a task creates `Jürgen Test` with
automatic sign-in, hides Edge's first-run prompts and turns off automatic updates; then the host saves
the `Automated-Testing` snapshot. Steps 2 to 6 below are then done.

When Hyper-V is on (Memory integrity, WSL 2 or Docker), VirtualBox runs on top of it ("NEM" in the
VM's `VBox.log`). Guests are slower then and have frozen during tests: the test reports "The guest
froze" after three minutes without a change on the guest's screen, keeps its evidence in
`<mode>-froze` (`-froze-2`, ...) and starts a new guest: up to three times if the tests had not begun, because the
launcher cannot be the reason then, and once after a freeze during the tests. Windows 10 then even stops while it starts if it has two
processors, so its VM has one (`-Processors` changes that).

**1. Prepare the host**

- Turn on hardware virtualization (Intel VT-x or AMD-V, often called "SVM" or "Virtualization
  Technology") in the PC's BIOS/UEFI settings if Task Manager → Performance → CPU shows
  "Virtualization: Disabled".
- Plan for about 64 GB of free disk space, 4 GB of RAM and 2 CPU cores for the VM.
- Install VirtualBox 7.2 from <https://www.virtualbox.org/wiki/Downloads> ("Windows hosts")
  into any folder. The test finds `VBoxManage.exe` on PATH or through the installer's
  registry entry, also on another drive.
- Download the Windows 11 ISO from <https://www.microsoft.com/software-download/windows11>
  ("Download Windows 11 Disk Image (ISO) for x64 devices"). No product key is needed: an
  unactivated test system works.

**2. Create the VM**

1. In VirtualBox choose **Machine → New**. Name: `PyApp-Windows11`; ISO Image: the downloaded
   ISO; Type/Version: Microsoft Windows, Windows 11 (64-bit). Tick **Skip Unattended
   Installation** so that you choose the account yourself.
2. Hardware: at least 4096 MB memory and 2 processors; leave **Enable EFI** on (Windows 11
   needs EFI, Secure Boot and the TPM 2.0 that VirtualBox adds for this version).
   Hard disk: create a new 64 GB disk. Finish.
3. In the VM's **Settings**: Network → Adapter 1 attached to **NAT** (the default);
   Shared Folders → none. Leave the other defaults.

**3. Install Windows**

1. Start the VM and install Windows 11 (Home or Pro, "I don't have a product key").
2. Create a local account `tester` with a simple throwaway password (setup requires one).
   It is the administrator you use to maintain the VM; the tests run as a second account.
   If setup insists on a Microsoft account, press **Shift+F10** on the network screen and run
   `start ms-cxh:localonly`. Use no personal account or data in this VM.
3. Decline the optional privacy and sync offers.

**4. Add the test account and sign it in automatically**

The tests run as a standard user (most people who get an app have no administrator rights)
whose name has a space and a non-ASCII letter, so the profile path, `%TEMP%` and uv's
folders have them too. The guest probe fails when the account does not match.

1. Install the Guest Additions: in the VM window's menu **Devices → Insert Guest Additions
   CD image**, open the CD drive in Explorer, run `VBoxWindowsAdditions.exe`, accept the
   defaults and restart. The test needs them for its `\\VBOXSVR` shares and screenshots.
2. Open **Command Prompt as administrator** (Start, type `cmd`, **Run as administrator**) and
   create the standard user `Jürgen Test` with another throwaway password; then make Windows
   sign it in at every start:

   ```bat
   net user "Jürgen Test" YourPassword /add
   reg add "HKLM\SOFTWARE\Microsoft\Windows NT\CurrentVersion\Winlogon" /v AutoAdminLogon /t REG_SZ /d 1 /f
   reg add "HKLM\SOFTWARE\Microsoft\Windows NT\CurrentVersion\Winlogon" /v DefaultUserName /t REG_SZ /d "Jürgen Test" /f
   reg add "HKLM\SOFTWARE\Microsoft\Windows NT\CurrentVersion\Winlogon" /v DefaultPassword /t REG_SZ /d YourPassword /f
   ```

   `net user` makes a standard user unless you add it to the Administrators group. The
   password is stored readable in the registry: use one you use nowhere else.
3. Restart the VM. It must reach the desktop of `Jürgen Test` without a sign-in screen.

**5. Set up Windows for the test account**

Do this signed in as `Jürgen Test`. Where Windows asks for administrator rights, enter
`tester` and its password.

1. Keep the desktop usable without anyone at the keyboard:
   - Settings → System → Power: screen and sleep timeouts **Never**.
   - Settings → Accounts → Sign-in options: "If you've been away" **Never**; no PIN.
   - Settings → Windows Update: **Pause updates** for the longest time offered, so no update
     restarts the guest during a test. Repeat this when you refresh the snapshot.
2. Open Edge (or install Chrome or Firefox), finish its first-run prompts and make it the
   default browser (Settings → Apps → Default apps).
3. Leave the taskbar visible (no auto-hide) and notifications on (Settings → System →
   Notifications).
4. Install no Python, uv or Git. In a Command Prompt, `where python` may list only
   `...\Microsoft\WindowsApps\python.exe` (the Store alias).
5. Bring [windows_guest.bat](src/windows_guest.bat) into the VM, for example through a
   temporary shared folder (VM Settings → Shared Folders → add the `pyapp_tools\src` folder,
   read-only) or by downloading the raw file from GitHub in the VM's browser.
6. Press **Win+R**, enter `shell:common startup` and copy the file itself (not a shortcut)
   into that folder (Windows asks for administrator rights). It starts at every sign-in, waits
   up to three minutes for the test's shares and then exits; that is harmless when you start
   the VM by hand.
7. Remove the temporary shared folder again: the test refuses a snapshot with shared folders.
8. Optional: shut down and take a snapshot named `Clean` now, for manual download tests.

**6. Take the snapshot and try it**

1. Shut Windows down (Start → Power → Shut down) and wait until VirtualBox shows the VM as
   **Powered Off**.
2. In VirtualBox select the VM, open **Snapshots** and **Take** one named `Automated-Testing`.
3. On the host run `checks\single\test_clean_windows.bat`. It never changes the snapshot:
   each guest is a linked clone that is deleted afterwards. A pass means the setup works.

To change the guest later (for example a new `windows_guest.bat` or browser): restore
`Automated-Testing`, start the VM, make the change, shut down, delete the old snapshot and
take a new one with the same name. Only one snapshot may have that name.

A VM made before the test account existed (tests running as `tester`) fails with "The guest
account is an administrator". Update it once: restore `Automated-Testing`, start the VM, do
steps 4.2, 4.3 and 5.1 to 5.3, then move the guest script for every account in an
administrator Command Prompt, and take the snapshot again:

```bat
move "%APPDATA%\Microsoft\Windows\Start Menu\Programs\Startup\windows_guest.bat" "%ProgramData%\Microsoft\Windows\Start Menu\Programs\StartUp\"
```

**Optional: Windows in another language**

Windows' language and code page change how it names folders, formats messages and converts
text for older programs. The guest log (`bootstrap.log`) lists the language and code pages
it ran with. To test another language, make a second VM:

1. In VirtualBox, **Clone** `PyApp-Windows11` as a full clone named for example
   `PyApp-Windows11-ja` (current state only).
2. In the clone, signed in as `tester`: Settings → Time & language → Language & region → add
   the language and make it the Windows display language; under **Administrative language
   settings → Change system locale** pick the same language. Restart.
3. Create its test account with a name in that language that has a space (for example
   `田中 テスト`), switch the automatic sign-in to it as in step 4, and do step 5 as that account.
   Choose a name the language's code page can write: `ü` cannot be written in Japanese.
4. Take its `Automated-Testing` snapshot and run
   `checks\single\test_clean_windows.bat --vm PyApp-Windows11-ja`. `check_all` tests only
   `PyApp-Windows11` and `PyApp-Windows10`.

### What gets tested

The host shares each input read-only and creates a separate evidence folder per guest.
It checks each payload hash, takes a final screenshot and removes each linked clone.
Allow up to 1,800 seconds per guest. The standalone command prints its own
`pyapp-windows-*` output directory in the same temporary location as the full report. If `online\bootstrap.log` is missing, check
Guest Additions, automatic sign-in and the Startup copy.

1. **Online** checks the Windows version, a standard user whose profile path has a space and a
   non-ASCII letter and a clean PATH, creates a project from the launcher
   ZIP and installs a pinned dependency. It checks crash logs, relocation to a path with
   spaces, Unicode and shell characters, real shortcuts, recovery from an interrupted
   environment swap and a missing import, then builds a self-contained copy.
2. **Desktop** uses the example app to check title and icon pixels, remembered position,
   minimize and restore, topmost state, tray registration and cleanup, concurrent starts,
   all five instance policies, Stop and a child process. It opens the taskbar button's jump
   list and switches "Always on top" off and on there, restarts Explorer while the app is only
   in the tray, checks both links of a crash notification and clicks "Open log". It samples
   handles and working set across tray cycles and sends input after the browser terminal
   reports its input prompt. With Edge as the default, the shortcut uses a disposable Edge app
   window to avoid first-run prompts. Other default browsers and explicit `BROWSER` choices are
   left alone. Review the screenshots for appearance and grouping.
3. **Download** follows a new user in the same guest: Edge downloads the full template ZIP (made
   from the tested launcher ZIP) from a local server, Explorer extracts it with its download
   mark, and Setup is opened like a double-click and confirmed in Windows' security warning. Setup
   must remove the marks, and the app must start and stop.
4. **More situations** opens the Settings, Edit-Code and Logs shortcuts, crashes the app in seven ways without
   a terminal (syntax error, exception, hard crash and silent exit, with and without a window) and once
   minimized, Ctrl+clicks the links of a crash report in Windows Terminal, clicks the announcement of a
   newer app release, changes the screen scaling to 150 % while the app runs and starts it again, turns off
   the app's notifications (the tray must still work, and the launcher must say what blocks them), switches the
   Python version, and pins the app to the taskbar: a crash must stay on the pinned icon, also after a move. Windows 10 has no Windows Terminal; its links are skipped there.
5. **Offline** boots a second fresh clone. Before boot the host disables every virtual
   network adapter and checks the result. The guest runs Setup from the self-contained
   copy with uv offline, verifies local executables and launches via the recreated shortcuts. The
   Browser shortcut must deliver keyboard input to the app, and Stop must end the app and its host.
   The probe must import the pinned dependency. The host removes the temporary payload
   after success. If a later desktop check fails, the offline check can still run when
   both SHA-256 hashes in `online/portable.txt` match the source and portable ZIPs.
   The desktop failure still fails the Windows stage.

### When a check fails in the VM

The checks in the online guest are independent: each starts with the original settings and script, and the next one runs
even if one fails. Only Setup and the move of the folder at the start are needed by all. The result
still is a failure, and nothing is repeated on its own. The printed table shows every check, and the evidence
folder has for each failed one:

| File | Contents |
| --- | --- |
| `failed-<check>.png`, `failed-<check>-later.png` | The screen right after the failure and some seconds later |
| `failed-<check>.txt` | Open windows, running programs with their start time and command, errors in Windows' event log |
| `results.txt` | Every check with `passed`, `failed` or `not ready`, and the reason |
| `log-button.xml`, `update-notification.xml` | The notifications as Windows got them, with their links |

`not ready` means that the guest was not in the state the check needs, for example because Edge did not end. That says
nothing about the launcher, but it has to be repeated. Repeat single checks with the command below the table, for example
`test_clean_windows.bat --vm PyApp-Windows10 --steps update-notification`. That is for looking into a failure and is no
complete test.

Before the checks start, the host switches off the background work of Edge and OneDrive in the clone
(`src/windows_quiet.ps1`): their updaters, hidden starts and notifications disturbed the checks. It needs the
administrator's password in `tester-password.txt` beside the VM, which the unattended setup saves. Without it, the test
account switches off what it can. The account also switches off warnings about a low battery: a VM shows the
battery of your PC.

### Company policies

`test_company_windows` uses a clone of `PyApp-Windows10` as a PC managed by a company. `check_all`, releases
and `test_clean_windows.bat` without `--vm` run it after the Windows 10 test. It needs the VM made by
[`setup_windows_vm.bat`, choice 5](#windows-10), with its `tester-password.txt`, Git (for OpenSSL) and the internet.

Before anything is installed, an administrator's script in the guest sets these policies:

- **Proxy:** Windows' firewall blocks every direct connection to the internet. `HTTPS_PROXY` leads to a proxy
  that this PC runs only for the test. It opens every HTTPS connection with its own certificate, which the guest
  trusts. The certificate names no address for withdrawals, like those of many companies.
- **Scripts:** AppLocker refuses scripts outside Windows and Program Files, so Windows PowerShell runs in its
  constrained language mode. Batch files are allowed.
- **Programs**, in the second half: only Windows, Program Files and `C:\Company Apps` may run programs.

| The standard user then does | Expected |
| --- | --- |
| Makes an app from the launcher ZIP | Works. The icons are missing, and one message says why. |
| Runs Setup, starts the app from its shortcut | uv, Python and a package come through the proxy |
| Lets the app fail | Crash log |
| Runs `make-self-contained` in a copy | Works |
| Runs Setup in the user folder while programs are blocked there | Fails and says what is blocked and what to do |
| Runs Setup and the app in the allowed folder | The portable copy works |

The guest's files (`results.txt`, one text per step, a screenshot) are in the printed evidence folder, in a
report under `windows\company`. Not covered: Windows Defender Application Control, a proxy that asks for a
password, and companies that also block batch files, where the launcher cannot start.

The check `startup-time` starts a small app 10 times with this launcher and 10 times with the last release (the newest
version tag), in turn in the same guest, so whatever slows the PC down hits both. All times are in
`online\startup.json`. It fails if the median is more than 30 seconds, or if the new version is clearly slower: its median
by more than 0.2 seconds and 10%, and its start the slower one in at least 81% of all pairs. By chance that happens about
once in 100 tests. Without version tags only the 30 seconds count, and the log says so. To measure only this:
`test_clean_windows.bat --vm PyApp-Windows11 --steps startup-time`.

A full versioned release defers the VM test until the new ZIP is ready. Failure restores
the version, changelog and compatibility baseline and keeps any previous ZIP. A standalone
check uses tracked working files and never replaces a release ZIP. Keep the Smart App Control and
desktop checks in the [release checklist](../docs/RELEASE_CHECKLIST.md).

## `inspect`: measurements and previews

| Batch | What it does |
| --- | --- |
| `inspect/get_startup_time.bat` | Measures warm startup until the main script runs in a temporary project copy. Defaults to classic console (`conhost`), Windows Terminal (`wt`, skipped if unavailable), `no_terminal`, `browser` (opens the default browser), and `direct` (the `.venv` Python baseline). Use `--targets` to select modes, including `terminal` for the configured terminal shortcut. Other options are `--runs`, `--timeout`, and `--keep`. Also available as `link - get_startup_time.cmd` in `pyapp_tools`. |
| `inspect/get_longest_paths.bat [count] [folder]` | Lists the longest paths, as `check_path_lengths --report`: never fails. Also available as `link - get_longest_paths.cmd` in `pyapp_tools`. |
| `inspect/show_splash_screen.bat [--seconds SECONDS]` | Previews the splash exactly as the next no-terminal start shows it (name, icon, next `splash_screen_messages` line, `app_version`), even when the splash setting is disabled. Stays open until you click it or press Escape; `--seconds` optionally enables automatic closing. Does not start the app or prepare its environment. |

## `maintain`: releases, data and Git settings

| Batch | What it does |
| --- | --- |
| `maintain/setup_test_pc.bat` | Prepares a new PC for all checks and says what you have to do yourself. See [A new PC](#a-new-pc). |
| `maintain/setup_windows_vm.bat` | Opens the VM setup menu. Also accepts `-WindowsIso PATH`, `-Guest` or `-Snapshot` for [clean Windows testing](#prepare-the-guest-once). |
| `maintain/release.bat [patch\|minor\|major\|X.Y.Z]` | Checks that a release is possible, runs `check_all` (including the [clean Windows test](#clean-windows-11) on the candidate ZIP for a full release. `--quick` runs only the quick checks), sets `LAUNCHER_VERSION`, saves the `PROTECTED_*` lists of `pyapp_settings.py` in `data/protected_baseline.json` (until the next MAJOR version the tests refuse to take an entry off), turns the `## unreleased` changelog section into `## <version> - <date>` and writes a zip of the tracked `DONT_CHANGE` files to `pyapp_tools/maintain/zip_releases` (ignored by Git except its `.gitignore`). Without a version it only checks. It refuses uncommitted changes unless you pass `--allow-dirty`, and commits nothing. It does not offer to run again. Also available as `link - release.cmd` in `pyapp_tools`. |
| `maintain/update_project_files.bat [--check]` | Makes `data/files` (what `Create missing project files.cmd` copies) match the files Git tracks outside `DONT_CHANGE`, without the `.ico` files: adds, replaces and removes files. Also rewrites `code/pyapp/DEVELOPER_SETTINGS_EXPLANATION.md`, the table of all settings, from `data/developer_settings_default.py`. Run it after changing a file outside `DONT_CHANGE` or the settings and commit both together. `--check` only lists the differences (exit code 1), as the `check_all` step "Project files copy" does. Does nothing in an app made from the template. |
| `maintain/regenerate_jump_list_icons.bat` | Rebuilds the bundled jump list ICOs from the dedicated jump list PNGs and shared overlay PNGs using the standard icon renderer. |
| `maintain/make_import_map.bat` | Regenerates `data/import_to_package.txt`, the import name to PyPI project list that `find_imports` uses for packages that aren't installed yet. Needs internet and takes a few minutes; progress is cached in `DONT_CHANGE/tmp`, so an interrupted run continues. Cached projects older than 30 days are read again. Options: `--count` (default 8000), `--workers`, `--output`, `--cache`, `--max-age-days`, `--refresh` (read every project again). |
| `maintain/enable_git_hooks.bat [--off]` | Turns both hooks on (or off) for this clone and for every later clone of the same repository on this PC: it sets `core.hooksPath` here and adds an `includeIf "hasconfig:remote.*.url:<this origin>**"` to your global Git configuration that points to `~/.gitconfig-pyapp-hooks` (Git 2.36+). Clones of other repositories and other PCs are not affected; Setup never changes Git settings, so people who clone the template do not get the hooks. In VS Code, the popup shows the hook's leading summary; full diagnostics are under **Show Command Output** (or View → Output → Git). |
| `maintain/ignore_local_environment_pins.bat [--off]` | Hide untracked `.python-version` and `uv.lock` from Git in this checkout. Writes local rules to the ignored `code/pyapp/generated/.gitignore`. Use `--off` to remove its rules. |

## The template's Git hooks

These are the hooks for working on PyApp-Template itself, turned on with
`maintain/enable_git_hooks.bat`. Apps made from the template get their own, simpler hooks
through the `git_hooks` setting (`../data/git_hooks/`), which Setup turns on.

| File | What it does |
| --- | --- |
| `src/git_hooks/pre-commit` | Stops a commit whose staged changes contain secrets or personal data, so nothing has to be taken out of a commit later, or whose staged launcher files fail Ruff's lint or format check (`src/check_staged_ruff.py`; checks what is staged, not the files on disk), or whose staged template settings differ from staged fallback defaults (`../scripts/settings/settings_defaults.py --staged`), or that would break what existing projects rely on (`src/check_protected.py`: runs `test_template_contract.py` when `code/pyapp` changes; the `PROTECTED_*` lists of `pyapp_settings.py` must match the code and keep every entry until a MAJOR version). Runs all four checks from an isolated checkout of the index, including staged checker code, Ruff configuration, exclusions and compatibility tests. Leaves the original index and working files alone; when everything passes it is silent in editors and shows one `✓` line in a terminal. `git commit --no-verify` skips it once. |
| `src/git_hooks/pre-push` | Stops a push whose commits contain secrets or personal data, including private commit emails: the last check before publishing, also for commits made with `--no-verify`. A push to `main` that changes launcher files without changing `CHANGELOG.md` is stopped too. Runs repository checks, `verify_launcher` and [branch-specific tests](#faster-development-pushes), in an isolated checkout of each distinct submitted commit tip (including non-HEAD branches). All checker code, configuration and tested files come from that commit; original refs/history remain available for leak and changelog checks. In a terminal each step is listed as it finishes, with its time. If Pyrefly 1.5.0 or newer is unavailable even through uv, verification fails. Missing Ruff still skips verification with a note. Git runs it during a push, not you; `git push --dry-run` tests it and `git push --no-verify` skips it once. |

The code these files run is in `src`.

**Failures** put the cause and the repair in the first output line, before test output or
tracebacks, so Git popups in editors explain the block at once: a failing test or checker, a
compatibility problem, a missing changelog entry, CRLF, README-table or test-group problems, or a
possible leak (staged changes for a commit, the affected commits for a push). Several failed
checks are summarized together. Lint and leak reports keep their exact locations; leak values
stay masked. **Show Command Output** has every affected file, clickable locations and the full
repair steps.

**What they check is what you submit.** `src/git_snapshot.py` exports the index (pre-commit) or
each distinct submitted commit tip (pre-push) into temporary repositories, with the submitted
checker scripts, configuration, attributes and test fixtures; untracked files and unstaged
changes cannot cause or hide failures. Shared read-only objects and mirrored refs keep history
checks working, and the checkout's line-ending policy is kept. Unresolved merges and
symlink/submodule entries fail instead of escaping the isolation. Diagnostics name the submitted
scope and map paths back to your files; the editor may show different content at those lines.
The temporary checkouts are removed afterwards; your index, working files and refs are never
rewritten, and Git's temporary index for path-only commits is honored. Ordinary test runs and a
manual `check_all` check the working files instead.

## Optional app checks on main

For maintainers who also keep an app in a clone with the template's hooks. Enable the Git hooks with `maintain/enable_git_hooks.bat`, then run this from your app repository:

```powershell
git config --local pyapp.checkAppOnMain true
```

Set `pyapp.appCheckTiming` to choose when the app checks run:

| Value | When it checks |
| --- | --- |
| `pre-commit` (default) | On local `main`, checks the staged snapshot. |
| `pre-push` | When the push targets remote `main`, checks the commit being sent. For example, `git push origin dev:main` is checked. |
| `both` | Runs the app checks at both times. |

For example, use `git config --local pyapp.appCheckTiming both` to enable both timings.

The selected hook blocks if an enabled checker reports a failure or cannot run. Ruff lint and
format check `code/` with the app's configuration and exclude the launcher, its `pyapp_api.py`
forwarder, generated files and builds. Pyrefly uses its default preset for app code unless a
submitted `pyrefly.toml` or `[tool.pyrefly]` in `pyproject.toml` defines the project scope and
rules. Put that configuration at the repository root or under `code/`. Its project scope should
cover your app files and exclude the launcher. Pyrefly queries the app environment made by
Setup when available.

Set `app_check_exclude_folders = ["code/vendor", "code/tests/fixtures"]` in
`developer_settings.py` to skip those folders and their contents in both local app hooks and
GitHub Actions. Use paths relative to the repository root. These exclusions add to the checkers'
own exclusions. Pyrefly 1.5 or newer is needed to add folders to a Pyrefly project configuration.

Both checkers are enabled by default when you opt in. Set either preference independently:

| Local Git setting | Values |
| --- | --- |
| `pyapp.checkAppRuff` | `true` (default) or `false`. Controls both Ruff lint and formatting. |
| `pyapp.appPyreflyPreset` | `project` (default), `basic`, `default`, `strict`, `all`, or `off`. An explicit preset overrides the app's preset. Explicit error settings in the app configuration still apply. |

For example, to run only strict Pyrefly:

```powershell
git config --local pyapp.checkAppRuff false
git config --local pyapp.appPyreflyPreset strict
```

Turn off this per-clone switch with `git config --local pyapp.checkAppOnMain false`. Both hooks
run locally. Merges on GitHub use the repository's own checks.

## GitHub Actions

The template's own workflows (`.github/workflows/pyapp-template-launcher-tests.yml` and
`pyapp-template-fresh-clone.yml`) run for pushes to `main` and `dev` and for pull requests to `main`, so problems show
before the release pull request. The launcher tests run in one
job per Python. The job `tests` collects their results, because the ruleset of `main` requires a check of that name. Their actions
are pinned by commit SHA, with the release in a comment; change both together. Changing a workflow
also needs its new digest in
`KNOWN_TEMPLATE_WORKFLOWS` (`scripts/github/template_workflows.py`), and changing
`.github/CONTRIBUTING.md` or `.github/SECURITY.md` one in `KNOWN_GUIDES`.

`pyapp-template-compile.yml` runs `test_compilation_presets` for pushes to `main`: it builds every preset and starts
the result. GitHub's Windows has Visual Studio, so this also tests Microsoft's compiler; a PC without it tests zig.
`test_compiled_app` is not part of it, because it answers windows on a desktop.

`pyapp-template-publish-command.yml` uploads the command `pyapp-template` ([cli](cli/README.md)) to PyPI. It
only runs when started by hand. The command has the version of the template release, set by `release.bat` in
`cli/pyproject.toml`. After each release on `main`: Actions >
"Publish the command pyapp-template on PyPI" > Run workflow. Started on another branch, it builds and tries the
package but uploads nothing. PyPI trusts this workflow file together with the GitHub environment `pypi`
(trusted publishing), so there is no token. The environment accepts only the branch `main`; renaming either needs the same change in the project's settings on
PyPI. A version on PyPI cannot be replaced, only followed by a higher one.

Use the [release checklist](../docs/RELEASE_CHECKLIST.md) to record the candidate commit, automated results,
desktop checks and artifact validation. Desktop state/attention rules are in
[WINDOW_LIFECYCLE.md](../docs/WINDOW_LIFECYCLE.md).
