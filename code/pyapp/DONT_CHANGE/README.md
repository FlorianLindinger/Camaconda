# PyApp-Template launcher (`DONT_CHANGE`)

This folder turns `code/main.py` into a Windows app: shortcuts with their own icon and taskbar
group, a Python and packages that set themselves up, logs, crash reports, a Stop shortcut and
developer tools. App developers edit `code/` and `code/pyapp/developer_settings.py`; everything
here is the machinery behind them and is replaced as a whole when the launcher is updated (dev
tool `update-launcher`).

This document explains how it works, file by file, for anyone who wants to understand, review
or change it. Single topics have their own documents:

| Document | Covers |
| --- | --- |
| [DEVELOPER_SETTINGS_EXPLANATION.md](../DEVELOPER_SETTINGS_EXPLANATION.md) | Every setting with its default, to search |
| [docs/RUNTIME_SETTINGS.md](docs/RUNTIME_SETTINGS.md) | Working folders, Ctrl+C policies, interpreter-crash cleanup, starting with Windows, logging and startup time |
| [docs/RUNTIME_OPTIONS.md](docs/RUNTIME_OPTIONS.md) | Maximize and power options, recovery arguments, batch entry points, browser controls, app/backend communication |
| [docs/WINDOW_LIFECYCLE.md](docs/WINDOW_LIFECYCLE.md) | Tray, foreground and completion transitions for each window host |
| [docs/RELEASE_CHECKLIST.md](docs/RELEASE_CHECKLIST.md) | What to check before a release, with recorded evidence |
| [docs/RELEASE_NOTES.md](docs/RELEASE_NOTES.md) | How to write the notes of a template or app release, with templates to copy |
| [browser_terminal/README.md](browser_terminal/README.md) | The browser terminal, a package that also works outside the launcher |
| [scripts/standalone/README.md](scripts/standalone/README.md) | The modules that can be copied into other projects |
| [toolkit/README.md](toolkit/README.md) | Optional building blocks for PySide6 apps: sidebar, saved widgets, tabs, threads |
| [pyapp_tools/tests/README.md](pyapp_tools/tests/README.md) | The launcher's tests: groups and what each file covers |
| [pyapp_tools/README.md](pyapp_tools/README.md) | Checks, release and maintenance tools for the template itself |
| [../compilation/README.md](../compilation/README.md) | `.exe` builds of the app with Nuitka or PyInstaller |
| [CHANGELOG.md](CHANGELOG.md) | Changes per version |

- [Overview](#overview)
- [Design rules](#design-rules)
- [What happens when you start the app](#what-happens-when-you-start-the-app)
  ([in the browser](#starting-in-the-browser), [what the app gets](#what-the-app-gets),
  [bringing the window to the front](#bringing-the-window-to-the-front))
- [Exporting traceback variables](#exporting-traceback-variables)
- [The other shortcuts](#the-other-shortcuts)
- [The Python environment](#the-python-environment)
- [Process control and Stop](#process-control-and-stop)
- [Errors, tracebacks and completion](#errors-tracebacks-and-completion)
- [Console output](#console-output)
- [Every file](#every-file)
- [Versions](#versions)
- [Tests, linting and type checking](#tests-linting-and-type-checking)
- [Licensing](#licensing)

## Overview

```text
 shortcut (.lnk)
   └─ B\W.bat / B\N.bat / B\B.bat             tiny batch file, the shortcut's target: console, no console, browser
        └─ scripts\bootstrap\run.bat
             ├─ scripts\bootstrap\ensure_runtime.bat   finds uv and a Python (cached in tmp\runtime.cmd)
             │    └─ scripts\bootstrap\resolve_runtime.py   only when the cache is stale: installs uv/Python
             └─ python -I -S scripts\entrypoint.py scripts\actions\start_program.py
                  ├─ scripts\env\venv.py: ensure_environment()   pyapp\generated\.venv matches uv.lock
                  └─ scripts\runtime\bg_watchdog.py   (new console, or hidden)
                       ├─ scripts\runtime\script_wrapper.py  ──runs──▶ code\main.py   (app's .venv Python)
                       └─ scripts\runtime\process_exit.py    success / failure / crash / Ctrl+C handling
```

Three Pythons can be involved, but usually they are the same installation:

| Name | What it is | Runs |
| --- | --- | --- |
| launcher Python | The project's Python, started with `-I -S`: isolated, no `site`, standard library only | everything in this folder except the wrapper |
| app Python | `code/pyapp/generated/.venv/Scripts/python.exe` | `script_wrapper.py` and `main.py` |
| uv's Python downloads | Python builds uv installs (per user, or inside the project with `python_source = "local"`) | the base of both of the above |

## Design rules

- **Standard library only, Python 3.8+.** Every `.py` file here runs on any Python uv can
  install, without packages: the app's packages can never break the launcher. Use
  `from __future__ import annotations` with `typing.List`, `Optional`, and `Union`
  so `typing.get_type_hints()` also works on 3.8 (Ruff preserves runtime typing).
  Use public protocols for structural types; no `match`, no parenthesized `with`, no
  `str.removeprefix`, no `functools.cache` (`pyapp_tools/tests/src/test_python38.py` checks this).
- **Name modules for their responsibility.** For example, `dev_tools/python_versions.py`
  handles developer commands, while `env/pythons.py` finds interpreters. Use snake_case
  for Python files and functions, PascalCase for types, and a leading underscore for
  private helpers. Give entry-point modules a short docstring describing their role in
  the launch sequence.
- **Settings are read when needed, never at import time** (`config.settings()`), so a mistake
  in `developer_settings.py` becomes a short message with a line number instead of a traceback.
- **Every tool is a plain module with a `main()`**, run by `scripts/entrypoint.py`, which owns
  the error, exit-code and "Press Enter" policy (see [Errors](#errors-tracebacks-and-completion)).
- **Cosmetic steps never stop the app.** Window icon, title, colors, focus and taskbar identity
  may fail on some systems; those errors are recorded in `tmp/diagnostics.log`
  (`scripts/diagnostics.py`) instead of being shown or silently lost.
- **Nothing outside the project folder is changed** except what the settings ask for: uv's own
  per-user folders, the Start Menu/Desktop shortcuts and the per-user uv/Python install.
- **Paths are defined once** in `pyapp_settings.py`. The batch and PowerShell files cannot
  import it and repeat a few folder names; change them together (and `code/pyapp/.gitignore`).

## What happens when you start the app

1. **Shortcut.** Setup creates `PyApp-Template.lnk` with target
   `conhost.exe "...\DONT_CHANGE\B\W.bat" <app id>` (classic console) and the AppUserModelID
   of this project copy. Its console starts minimized. The `(no Terminal)` shortcut targets
   `conhost.exe --headless "...\B\N.bat" <app id>`: a console without any window. `--headless` is
   not documented by Microsoft; it is what pseudoconsoles (ConPTY) run on. The opener shortcuts
   (Settings, Edit-Code, Logs, Crash-Logs, open_folder) start headless too; Stop does not.
2. **`B\W.bat` / `B\N.bat`** set `PYAPP_LAUNCH_MODE` (`terminal` / `no_terminal`) and
   `PYAPP_ENTRY_SCRIPT=scripts\actions\start_program.py`, then call `scripts\bootstrap\run.bat`.
3. **`scripts\bootstrap\run.bat`** calls `ensure_runtime.bat` and then runs
   `"%PYAPP_PYTHON%" -I -S -X utf8 scripts\entrypoint.py "%PYAPP_ENTRY_SCRIPT%" %*`.
   For `no_terminal`, and for openers whose `B\*.bat` set `PYAPP_MAY_START_HIDDEN=1`, it sets
   `PYAPP_HIDDEN_START=1` (not when `PYAPP_ENTRYPOINT_NO_PAUSE=1`): such
   a start takes only the fast paths of `ensure_runtime.bat` and `ensure_environment()`. Anything
   slower (installing uv, Python or packages, a changed `python_version`) and every failure end it,
   and `run.bat` runs itself again in a visible, minimized `conhost.exe` with `PYAPP_VISIBLE_RESTART=1`,
   which shows progress and errors like a terminal start. Nothing in a window-less console can wait
   for a key (a `pause` there would hang unseen).
4. **`scripts\bootstrap\ensure_runtime.bat`** creates `tmp\` if needed and loads `tmp\runtime.cmd`
   (the paths of uv and the launcher Python) when its stamp still matches: this folder's path
   (a copied project never uses the original's uv/Python), the time and size of
   `developer_settings.py` and the time/size of `pyapp\generated\.python-version`, and both executables
   exist. Otherwise it runs `resolve_runtime.py`. The cache is UTF-8 and read with code page
   65001 unless its first line is `rem ascii`, so non-ASCII project paths work.
5. **`scripts\bootstrap\resolve_runtime.py`** (only when the cache is stale) reads the `[bootstrap]`
   settings from `developer_settings.py` with a line parser (one-line literals; the last
   definition wins, like Python), finds or installs uv (`uv_prefer`, `uv_install_if_missing`,
   `uv_version`; a local uv is downloaded from GitHub and checked against its SHA-256), finds
   or installs the project's Python with uv (`pyapp\generated\.python-version`, else `python_version`),
   checks the 3.8 minimum and writes the cache. It holds `tmp\bootstrap.lock` so two starts
   do not install at the same time.
6. **`scripts\entrypoint.py`** puts the `code` folder on `sys.path` and runs
   `scripts\actions\start_program.py`'s `main()`.
7. **`scripts\actions\start_program.py`** validates the settings, resolves the launch mode (`conhost`,
   `wt`, `browser` or `no_terminal`; Windows Terminal falls back to the classic console when missing),
   gives its own minimized window (if it has one) the app's title, icon and taskbar group, applies
   `instance_policy` (allow / focus the running one / ask / replace / block, see
   `scripts\instance_policy.py`), deletes old run folders when no instance is running and
   calls `ensure_environment()` (see [The Python environment](#the-python-environment)).
   It then reserves a run folder `tmp\runs\<id>\` and starts the watchdog in a new console
   (`conhost.exe` or `wt.exe`), in the [browser terminal](#starting-in-the-browser) or hidden, and waits until the watchdog writes
   `startup.json` ("started", "cancelled" or an error). Then this window closes.
   A `no_terminal` start is the exception: before its own imports and checks, `start_program.py`
   reserves the run folder and starts the hidden watchdog, which loads while the launcher works and
   then waits for `launch.json` (go, with the final environment changes, or cancel; it also ends
   when the launcher ends without deciding). A visible terminal is never started before the checks.
8. **`scripts\runtime\bg_watchdog.py`** puts itself into a Windows job object (so Stop can end
   every process the app starts, see [Process control](#process-control-and-stop)), registers
   the run in `tmp\running\` under the instance policy, sets the console's title, icon, colors
   and taskbar identity, opens the log file, and starts the app Python with
   `script_wrapper.py --config tmp\runs\<id>\wrapper.json`. When the `.venv` is a CPython venv of
   the launcher's own Python, it starts that base `python.exe` directly with `__PYVENV_LAUNCHER__`
   set, as the venv's `python.exe` would (one process start less; `sys.executable`, `sys.prefix` and
   `sys.path` are the same), from a copy named `<program_name>.exe` in `tmp\app-python`, so that Task
   Manager's Details tab shows the app's name. It shows the app's output in the
   console; the wrapper writes the log. Output that bypasses Python's streams (native code, child
   processes) goes to `output.log` in the run folder (`tmp\runs\<id>`) first, which the wrapper merges into
   the log as it arrives; after a failure with output the watchdog moves it next to the log as
   `<log>.output.log`, otherwise it is deleted. It waits for the app to end,
   unregisters, and calls `process_exit.py` with the outcome. In no-terminal mode a completion
   window only appears when something needs to be shown.
9. **`scripts\runtime\script_wrapper.py`** runs inside the app Python. It removes the launcher's
   variables from the environment, sets `sys.argv` (`main_args`) and `sys.path[0]` exactly
   like `python main.py`, adds the `code` folder immediately after the main script's folder
   when they differ, sets up the log and the print/input prefixes, writes `ready`, and runs
   `main.py` with `runpy`. It records the outcome in `result.json` and, for exceptions
   (including `SystemExit` with an error code and errors in worker threads or Tkinter callbacks),
   a traceback report in `traceback.json` (format in `scripts\runtime\_pyapp.py`).
10. **`scripts\runtime\process_exit.py`** reads the report and applies the settings for the outcome:
    title, window colors, icon, sound, crash log, opening the log or `main.py`, keeping the
    window open. For a missing package it offers to install it and restart.

### Starting in the browser

From the browser terminal shortcut (`B\B.bat`, mode `browser`), `start_program.py` hands over to
**`scripts\runtime\browser_host.py`**, which runs hidden. It starts the self-contained
[`browser_terminal`](browser_terminal/README.md) package with the launcher's diagnostics log. The
package starts the watchdog in a Windows pseudoconsole (ConPTY), serves its page (xterm.js,
bundled) on `127.0.0.1` with a token, streams the console over a WebSocket and opens the page in a
new tab of the default browser.

- **Start time.** `browser_host.py` binds the port and opens the page before it loads the package
  (the browser's request waits for the server), and the watchdog starts while the page loads. The
  watchdog waits until the console has the page's size (`PYAPP_BROWSER_CONSOLE_READY`) before it
  writes anything.
- **The window.** It finds the browser window by the page's unique first title, brings it to the
  front, and stores its handle in the run folder (`browser-window.json`, used by
  `instance_policy = "focus"`).
- **The address** is stable per project copy (`scripts\browser_links.py`):
  `http://<name>.localhost:<port>/<key>/`, with a port derived from the taskbar identity and a
  per-PC key in `generated\browser_terminal_key.txt` (not committed, readable for everyone who can read the folder), or `browser_terminal_address`.
  Setup shows it and registers the start link `<name>://start` for the current user (HKCU), which
  starts the browser terminal shortcut's launcher.
- **Icons and colors.** Window icon and `color` changes cannot pass through a pseudoconsole:
  `console_tools` appends them to `browser-ui.jsonl`, and the page applies them.
- **Closing the page** ends the program after a 5-second grace period (a reload reconnects), like
  closing a console window.

### What the app gets

The launcher passes these environment variables to the app and the modules it imports. They are
strings in `os.environ`, not Python variables.

| Variable | Value |
| --- | --- |
| `PROGRAM_NAME`, `APP_VERSION` | `program_name`, and `app_version` (empty when not set) |
| `ICON_PATH` | The app's `.ico` |
| `APP_ID` | The app's taskbar identity (AppUserModelID) |
| `PROGRAM_HAS_TERMINAL` | `1` with a terminal, `0` without |
| `LOG_PATH`, `LOG_DIR` | This run's log file and its folder; empty when logging is off for this start |
| `CRASH_LOG_DIR` | The crash-log folder, with date placeholders and relative paths resolved; empty when crash logs are off |
| `WDIR_IS_SCRIPT_DIR` | `1` when the working folder is the main script's folder, otherwise `0` |
| `CLOSE_AFTER_SUCCESS`, `CLOSE_AFTER_FAILURE` | `1` when the window closes right after that outcome |
| `TITLE_AFTER_SUCCESS`, `TITLE_AFTER_FAILURE` | The completion titles, with the program name filled in. Fields such as `{message}` are still in them. |
| `SUCCESS_ICON_PATH`, `FAILURE_ICON_PATH` | The completion icons, for a GUI |
| `SETTINGS_ICON_PATH`, `LOG_ICON_PATH`, `CRASH_LOG_ICON_PATH`, `OPEN_CODE_ICON_PATH` | Icons for matching GUI buttons |
| `JUMP_LIST_*_ICON_PATH` | The bundled standalone ICOs, also when the app has its own pictures in `icons/`. Replace `*` with `CHECK_FOR_UPDATES`, `CRASH_LOGS`, `FOLDER`, `LOGS`, `MINIMIZE_TO_TRAY`, `OPEN_CODE`, `REPORT_PROBLEM`, `REQUEST_FEATURE`, `RESTART`, `SETTINGS` or `STOP`. |
| `USER_SETTINGS_PATH` | The active user settings file, resolved using the storage mode in `developer_settings.py`; empty when disabled |
| `PROJECT_DIR` | The project folder that contains `code/`, whatever the working folder. Not uv's project folder in `pyapp/generated/`. |
| `START_DIR` | The folder the app was started from, also when it runs from its script's folder |

For example, `root.title(os.environ["TITLE_AFTER_SUCCESS"])` reuses the completion title. The
paths create no files or folders: the settings file or icons may be missing, and the crash-log
folder normally appears only when a report is written, so check that a path exists before
opening it. `python main.py` and Start without launcher do not set these variables; use
`os.environ.get("USER_SETTINGS_PATH", "")` when the app must also run that way.

### Bringing the window to the front

These settings restore the classic console or the browser terminal and ask Windows (or the
browser) for focus. Windows and browsers may refuse; native Windows Terminal focus is not
supported, because its pseudoconsole window is deliberately left hidden. Hidden starts never
show a window.

- `bring_to_front_on_first_print` (default `False`): on the app's first nonempty write to stdout
  or stderr, also from imported modules, once for both streams. Starting, silent logging and the
  launcher's own startup output do not count.
- `"to_front"` in `on_success` (default: not in it) and `on_failure` (default: in it): after the
  report, the opened log and the sound, when the window stays open. It does not override `"close"`:
  to show a finished window, use `on_success = ["to_front"]`. Ctrl+C does not count as a failure here and never asks
  for focus. Recovery that keeps the window open can also ask for focus.

The wrapper records the actual exception category separately from its class name.
A clean explicit exit writes only the small result record. The watchdog uses that record
for the log summary and checks for late worker failures before reporting success.

## Exporting traceback variables

After a crash with a crash log, the local/global variable snapshot is saved beside it as
`<crash log name>_variables.txt` when it is at most 1 MB (`VARIABLES_AUTO_SAVE_BYTES` in
`scripts/runtime/process_exit.py`); for larger snapshots the menu shows the size and offers to
save the file. Choose Open on the next menu to view it. Both crash and missing-package menus
also offer clipboard copying. A forced stop can leave no traceback or variables to export.
Without a crash log, choosing it creates a separate `pyapp-variables-*.txt` file in the system
temporary folder. Automatically closing windows do not acquire an extra prompt.

The 1 MB limit counts the exact UTF-8 bytes saved with LF endings. The same two-step
Save and Open choice applies when logging is disabled. Within one snapshot, frames from
the same module refer to a single copy of its globals. Capture limits rendered names and
values to eight million characters, with an omission marker where the budget runs out.
This cannot limit how long an individual custom representation takes.

Values are captured in the temporary traceback JSON while the Python frames are still available;
ordinary terminal output and crash logs never include the variable section.
The snapshot lists locals/globals per traceback frame, including visible exception chains,
exception-group children, and captured worker-thread/shutdown errors. Values are **not redacted**.
Capture previews exact built-in scalars and containers (40 items, 4096 characters per value,
limited nesting). Custom objects, including arrays, get type labels to avoid executing application
`__repr__` code during failure handling. A shared 250 ms budget is checked between variables.
Native crashes without a Python traceback, compilation failures without live app frames, and
threads absent from the traceback cannot provide their variables.

## The other shortcuts

Setup leaves each generated shortcut's **Start in** property empty, so it does not retain an
old folder after the link is moved. With `working_directory = "<shortcut>"`, the app keeps
the starting folder Windows supplies. This uses the shortcut's position when Windows starts
it there; the launcher does not determine the `.lnk` file's physical location. With `""`,
the app switches to the main script's folder. Direct batch starts keep the caller's starting
folder when enabled. Import paths are independent of this setting.
Run Setup to clear **Start in** on existing generated shortcuts. Explicit `wdir` overrides
passed to the shortcut generator are still honored.

| Shortcut | Target | What it does |
| --- | --- | --- |
| `Stop <name>` | `B\Q.bat` → `scripts\actions\stop_program.py` | Stops every running instance of this project copy (see below) and closes after a short countdown. |
| `<name> - Settings` | `B\S.bat` → `scripts\actions\open_file.py` | Opens the user settings file (`user_settings_path`). |
| `<name> - Edit Code` | `B\M.bat` → `scripts\actions\open_file.py` | Opens the file set in `main_script_path`. |
| `<name> - Logs` / `- Crash Logs` | `B\L.bat` / `B\C.bat` → `scripts\actions\open_folder.py` | Opens the log / crash-log folder. |
| `<name> - Help` | `B\H.bat` → `scripts\actions\open_file.py` | Opens `help_url_or_path` (a web address or a file); only made when it is set. |
| `<name> (Browser)` | `B\B.bat` → `scripts\actions\start_program.py`, mode `browser` | The app with its console in a browser tab (see `browser_terminal`). |

The "open" shortcuts carry no path: on every click their `B\*.bat` runs
`scripts\actions\open_file.py` / `open_folder.py`, which read the current settings
(`main_script_path`, `user_settings_path`, the log folders) and open the file in VS Code
(else Notepad) or the folder in Explorer. So they follow a changed setting without Setup, and their
command line stays short. Resolving costs about 0.2 s per click compared with a stored path.

`Setup - run first and after folder move.cmd` (project root) runs `scripts\actions\setup.py`: banner,
environment, then every enabled shortcut (project folder, Start Menu, Desktop), and removes the
shortcuts it created earlier that are no longer wanted. `code\pyapp\Open Developer Tools Menu.cmd`
and `code\pyapp\compilation\Compilation Tools Menu.bat` run `scripts\dev_tools\main.py <command>`
([developer tools](../README.md#developer-tools)),
and `code\pyapp\icons\*.cmd` run `scripts\actions\gen_icons.py`.

## The Python environment

`code/pyapp/generated` is the uv project directory. `developer_settings.py` is the only file people edit:

- `python_version` is the requested Python; `pyapp/generated/.python-version` records the one the
  project actually uses (written on the first start). A different `python_version` opens a
  migration menu (re-lock keeping versions, upgrade all, empty package list, keep, write back).
  `""` and loose requests (`"3"`, `">=3.12"`, a range `"3.12-3.14"`) record the resolved `X.Y`
  (`X.Y.Z` when the request allows only some patches of it) and count as unchanged while that
  version is inside them, so a newer Python release never leaves `uv.lock` unused
  (`scripts/standalone/python_request.py`; uv has no range syntax, so ranges become `>=3.12,<3.15`).
- `packages` is the dependency list. `pyapp/generated/pyproject.toml` is **generated** from it
  (`scripts/env/pyproject.py`) with `requires-python = "==X.Y.*"` and `required-environments` for
  64-bit Windows, so uv never locks a release without a Windows build (PyQt5's `pyqt5-qt5` 5.15.19). Its header records the list
  it was generated from, so a change made in the file itself (e.g. `uv add` in the package
  terminal) is copied back into `packages` instead of being overwritten.
- `pyapp/generated/uv.lock` pins every package with hashes; commit it together with the settings.
- `pyapp/generated/.venv` is the app's environment.

`ensure_environment()` (`scripts/env/venv.py`) runs on every start and by Setup and the dev tools:

1. **Fast path:** when `tmp/environment.ok` matches a fingerprint of everything below
   (project folder, interpreter, uv, `pyproject.toml`, `uv.lock`, `.python-version`, the venv's
   `pyvenv.cfg`, `python.exe` and `site-packages`), it returns immediately.
2. Otherwise, under `tmp/environment.lock`: regenerate `pyproject.toml`, `uv lock` when it
   changed (offline first), re-link `.venv` to the project's Python when the project moved
   (`uv venv --allow-existing`, keeps the packages, works offline) or rebuild it beside the old
   one when the Python minor version changed, then `uv sync --locked --inexact` (offline first),
   and write the new stamp.

Downloads happen only when needed. If the chosen uv cannot install the requested Python and does
not list it among its downloads (`uv python list <request> --only-downloads`), the newest uv is
fetched to `%LOCALAPPDATA%\PyApp-Template\uv` (never on PATH), the install is retried, and that uv is
used from then on while it is newer. When the uv lists it, the download itself failed (offline,
proxy) and no other uv is fetched; when its answer is unclear, the newer uv is fetched anyway.
When uv must be downloaded, an exact `uv_version` pin downloads that release directly and
`""` downloads latest. A range such as `">=0.9,<0.10"` selects the highest matching stable
release with a Windows archive and SHA-256 checksum for this PC's architecture. Range lookup
uses the paginated [GitHub releases API](https://docs.github.com/en/rest/releases/releases#list-releases)
at `api.github.com`; downloads use `github.com`. Both must be reachable through the proxy/firewall.
An already available bootstrap uv that satisfies the range can be reused. If no release matches,
installation stops with a clear error and leaves the installed uv unchanged.

`scripts/env/uv.py: uv_environment()` builds uv's environment variables and mirrors
`set_uv_environment` in `resolve_runtime.py`; keep both in sync (a test compares the variables
both remove). The user's other `UV_*` variables are kept, `UV_CACHE_DIR` too unless
`uv_cache = "local"`; those that would change what uv does with the project (`UV_OFFLINE`,
`UV_FROZEN`, `UV_LOCKED`, `UV_NO_SYNC`, `UV_PYTHON_DOWNLOADS`, ...) are removed. Python
lookups run from the system temp folder, because uv would otherwise treat `pyapp/generated/.venv` as
"the" Python; project commands use `code/pyapp/generated`.

Self-contained folders (`make_self_contained` dev tool): uv in
`pyapp/generated/uv`, Python in `pyapp/generated/pythons`, the uv cache optionally in
`pyapp/generated/uv-cache` (not needed: packages are copied into `.venv`, not linked to the cache). The `.venv` is relocatable and re-linked after a
move, so a copied folder works offline on another PC.

## Process control and Stop

- **Registry.** `tmp/running/` holds one record per running watchdog
  (`scripts/runtime_state.py: ProcessRegistry`): PID, process creation time and executable (so a
  reused PID is never mistaken for the app), console window, app process, run folder and job
  name. A project-specific named Windows mutex serializes changes; it is never held while waiting.
- **Job objects.** The watchdog creates a Windows job and puts itself in it before starting the
  app, so every process the app starts (also grandchildren) belongs to the job.
- **Stop** (`scripts/actions/stop_program.py`, and `instance_policy = "replace"`) first asks each
  instance to close: `WM_CLOSE` to the app's windows, or Ctrl+C to its console
  (`scripts/runtime/send_ctrl_c.py`, a small detached helper, because a process can only send Ctrl+C to
  a console it is attached to). It writes `stop-requested` into the run folder, so the watchdog
  ends without sounds, menus or prompts. After `stop_timeout_seconds` the job is terminated
  (fallback: the process tree, via Toolhelp and `TerminateProcess`; no `taskkill`/WMI).
- **Taskbar identity.** Each project copy has its own AppUserModelID: program name plus a hash of
  program name and project folder (`scripts/desktop/shortcuts.py: project_app_id`). Setup stores it in
  the shortcuts (`scripts/standalone/com_tools.py`); the launcher sets it on its consoles and the app's
  process. The no-terminal shortcut uses the same ID plus `W`, and so does the completion window
  of a no-terminal launch, so each window groups with the shortcut that started it.
- `scripts/desktop/windows_focus.py` brings a running instance to the front (`instance_policy = "focus"`).

## Errors, tracebacks and completion

- **Expected problems** (`scripts/errors.py`): `SettingsError` (wrong setting),
  `SetupError` (uv/Python/download problems) and `LaunchCancelled`. `entrypoint.py` shows them
  as one red ERROR line without a traceback; mistakes inside `developer_settings.py` itself
  (syntax error, `Ture`, ...) are reported with their line number.
- **Unexpected errors** in a tool: the tool's `fail_message`, then the traceback.
- **Ignored errors** (cosmetic steps): `diagnostics.note_ignored()` appends them to
  `tmp/diagnostics.log` (the `status` dev tool shows the count; `PYAPP_DEBUG=1` prints them).
- **Shutdown callbacks (`atexit`).** A failing application callback is reported as a failure even
  when Python exits with code 0. Python 3.10+ uses `sys.unraisablehook`; on Python 3.8/3.9 the
  wrapper intercepts registrations made after its setup while keeping Python's native shutdown
  order and `unregister()` behavior. Callbacks registered before that setup, or through a saved
  reference to the original registration function, are outside the older-version workaround.
- **Exit codes** between the wrapper and the watchdog (`WrapperExit`) and between the watchdog
  and `process_exit.py` (`ExitMode`) are defined in `scripts/runtime/_pyapp.py`, with deliberately
  different numbers and an explicit mapping (`EXIT_MODE_FOR_WRAPPER_EXIT`).
- **Traceback reports.** The wrapper removes its own and `runpy`'s frames, so a report looks
  like `python main.py`. It stores CPython's formatting (used for exception groups) and a
  structured chain (cause/context, notes) with `traceback_lines_before` / `_after` source lines
  for the app's own files. These counts are configured in `pyapp_settings.py`.
  `scripts/traceback_render.py` renders it: full paths as
  `path:line in function`, a `>` at the failing line, then the error and the script, time and
  Python details; in color on black so it stays readable on any window color, plain in crash
  logs.
- **Outcomes** (`process_exit.py`): `success`, `failure` (an exception, a non-zero exit, an
  interpreter crash such as an access violation, no report written, or a launcher error) and
  `keyboard_interrupt`. The lists `on_success`, `on_failure` and `on_ctrl_c` say what happens then.
  `config.py` turns them into one True/False attribute per action (`EVENT_ACTIONS`), which the launcher reads
  and which apps from before the lists still set directly. Window titles are
  `terminal_title_after_*` f-strings evaluated in `developer_settings.py`; `render_title` then fills in the fields.
  `sound_after_success` / `sound_after_failure`
  select the WAV files (empty disables playback). Failures turn the window black. Every non-success
  writes a crash log unless `enable_crash_log = False`.
- **Missing packages**: a `ModuleNotFoundError` for an import that is not one of the app's own
  modules offers to add the package (`uv add`), install it without recording it, find all
  imports (`scripts/import_finder.py`), open the package terminal, or quit; then it restarts.

## Console output

All launcher windows share one look (`scripts/console_tools.py`): `print_heading` (cyan
"── Title ──"), `print_step` ("» doing something"), `print_info` (grey notes),
`print_success` / `print_warn` / `print_error` (OK, !, ERROR badges), `ask`,
`wait_for_enter`, `print_choices` (numbered menus) and `print_fields` (aligned values). Colors
appear only on a real console, never in redirected output or log files. Windows that stay open
for a while (Setup, dev tools, installing Python or packages) start with the program name in
ASCII art (`scripts/banner.py`). The batch/Python bootstrap and the
`.cmd` files use the same badges.

In interactive Windows terminals, Setup and longer developer commands show an animated progress
bar on the taskbar. Yellow means `INPUT REQUIRED` at a PyApp prompt or `CHECK OUTPUT` for a result that
needs review. Green means success and red means failure. Cancellation clears the bar. A result stays
visible through the closing prompt or until you return to the menu. Windows permission dialogs
and prompts from external programs manage their own UI.

## Every file

### Root of `DONT_CHANGE`

| File | Purpose |
| --- | --- |
| `README.md` | This document. |
| `CHANGELOG.md` | Changes per version; the newest heading matches `LAUNCHER_VERSION`. |
| `TODO.md` | Open items and ideas. |
| `Create missing project files.cmd` | For a download of only this folder (the launcher release zip): moves the folder to `code\pyapp\DONT_CHANGE` if it is elsewhere (`X\DONT_CHANGE` and `X\code\DONT_CHANGE` become `X\code\pyapp\DONT_CHANGE`; an existing `DONT_CHANGE` there stops it), then creates every project file outside `DONT_CHANGE` that is missing, copied from `data\files` (the same files as in GitHub's download). Existing files are listed as skipped, never replaced; an existing `.gitignore` or `.gitattributes` is compared rule by rule, and only the template rules it lacks are shown as a warning. With Git installed, it then asks Git (`git check-ignore`) whether the project's ignore rules would leave out any project file, icon or kept `generated` file, and names the rule that does. The `.ico` files are not in the copy (nine tenths of its size): missing ones are built from `icon.png`, as `regenerate icons.cmd` does. It copies `developer_settings.py` first, because the bootstrap needs it; `scripts\actions\create_project_files.py` does the rest. |
| `LICENSE.md` | License of this folder (MIT), which also covers the bundled banner font. |
| `app_api.py` | What main.py gets with `import pyapp_api`: notifications, `on_stop`, taskbar progress and badge, dialogs, `keep_awake`, `report_error`, `restart`, forwarded starts, package changes. Standard library only, Python 3.8+, no-ops without the launcher; the names are `PROTECTED_APP_API_NAMES`. The wrapper registers it as `pyapp_api`. |
| `pyapp_settings.py` | Every internal path and constant (`LAUNCHER_VERSION`, folders, icon paths, file names, defaults, the `PROTECTED_*` lists). Imported by almost everything; changes nothing on import. |
| `ruff.toml`, `pyrefly.toml` | Lint and type-check settings for this folder only (Python 3.8, Windows, 120 columns). |
| `.gitignore`, `.gitattributes` | Keep `tmp/`, caches and `__pycache__` out of Git; CRLF for batch files, LF for the Git hooks. |
| `docs/` | `RUNTIME_SETTINGS.md`, `RUNTIME_OPTIONS.md`, `WINDOW_LIFECYCLE.md`, `RELEASE_CHECKLIST.md` and `RELEASE_NOTES.md` (see the table at the top). |
| `browser_terminal/` | The browser terminal, self-contained ([its README](browser_terminal/README.md)). |
| `toolkit/` | Optional PySide6 widgets for apps ([its README](toolkit/README.md)). The launcher never imports it. It has its own Ruff and Pyrefly settings. |
| `tmp/` | Created at runtime, never committed: `runtime.cmd` (bootstrap cache), `environment.ok`/`.lock`, `bootstrap.lock`, `running/` (registry), `runs/<id>/` (per-run files: `launch.json`, `wrapper.json`, `ready`, `startup.json`, `result.json`, `traceback.json`, `bootstrap.log`, `stop-requested`; deleted by a launch, Stop or Setup when no instance is running and the folder is at least 5 minutes old), `diagnostics.log`. Safe to delete while the app is not running. |

### `B/`: entry points

The shortcut targets (short names keep the shortcut command line short) and `run.bat`.

| File | Started by | Does |
| --- | --- | --- |
| `W.bat` | the main shortcut | `start_program.py` with a terminal |
| `minimize_to_tray.bat` | the jump list's "Minimize to tray" | `tray_program.py`: hides the running app's window into the tray, or a notification when it is not running |
| `restart.bat` | the jump list's "Restart" | `restart_program.py`: stops the running app, then starts the clicked button's shortcut target again |
| `check_for_updates.bat` | the jump list's "Check for updates" | `check_for_updates.py`: asks GitHub now for a newer release of the app, shows the answer and offers to install it; with `choose` ("Change version") lists all releases |
| `N.bat` | `(no Terminal)` shortcut | `start_program.py` without a terminal |
| `B.bat` | Browser terminal | `start_program.py` in mode `browser` |
| `Q.bat` | `Stop` shortcut | `stop_program.py` |
| `S.bat`, `M.bat`, `H.bat` | Settings / Edit Code / Help | `open_file.py` (the file from the current settings, or the help's web address) |
| `L.bat`, `C.bat` | Logs / Crash Logs | `open_folder.py` (the folder from the current settings) |
| `batch_shortcut.bat` | the `.cmd` files in `batch_shortcuts\` (`generate_batch_shortcuts_for_args_launch`) | Called without arguments: finds the launcher Python and sets the paths those files hand the user's arguments to, so they name no other launcher file. |
| `run.bat` | every script outside `DONT_CHANGE` (Setup, dev tools, icons) | `run.bat setup`, `icons`, `icons-help` or `dev <command>`: the matching tool. It and the other paths in `PROTECTED_PATHS` (`pyapp_settings.py`) keep their place; everything else in this folder can move between versions. |

### `scripts/bootstrap/`: before any Python is known

| File | Purpose |
| --- | --- |
| `run.bat` | Runs `%PYAPP_ENTRY_SCRIPT%` through `entrypoint.py` with the launcher Python; pauses on bootstrap failures. |
| `ensure_runtime.bat` | Creates `tmp\`, loads the cached uv/Python paths or calls `resolve_runtime.py`; sets `PYAPP_UV` and `PYAPP_PYTHON`. |
| `resolve_runtime.bat` | Gets any working uv and Python with tools built into Windows (`curl`, `tar`), then runs `resolve_runtime.py`. No PowerShell script, so policies that block those don't matter. |
| `resolve_runtime.py` | Reads the `[bootstrap]` settings, finds/installs uv (`runtime_uv.py`) and the project's Python, writes `tmp\runtime.cmd`. |
| `runtime_uv.py` | Finds, chooses, downloads and checks uv. |
| `runtime_base.py` | What the two share: folders, messages, reading the settings, version rules, running programs, downloads, the lock. |

### `scripts/actions/`: entry tools

Each has a `main()`, run by `entrypoint.py`, except `start_without_launcher.py`.

| File | Purpose |
| --- | --- |
| `start_program.py` | Launch: settings, instance policy, environment, run folder, starts and waits for the watchdog. |
| `stop_program.py` | The Stop shortcut. |
| `setup.py` | Setup: banner, environment, shortcuts (project folder, Start Menu, Desktop), removal of stale ones, Git hooks, GitHub workflows, `DEVELOPER_SETTINGS_EXPLANATION.md` of this launcher version, the package-files question. |
| `create_project_files.py` | Run by `Create missing project files.cmd`: copies the project files that do not exist yet and lists the created and the skipped ones. |
| `open_file.py`, `open_folder.py` | The "open" shortcuts (resolve the target from the settings). |
| `tray_program.py` | The jump list's "Minimize to tray": signals each running watchdog (named event); a Windows notification when nothing runs. |
| `start_without_launcher.py` | Used by `Start without launcher.cmd` and `Start without launcher --LINUX.sh` in `code/pyapp/fallback_start`. Runs the main script directly after showing the script, Python, packages and their folders. Windows tries the app `.venv` before system Python; Linux uses `python_command` in the shell file or system Python on PATH, without inspecting the generated environment. The Linux entry accepts Windows separators in relative settings paths. Standard library only and independent of every other launcher file; a protected path. |
| `gen_icons.py` | Builds the `.ico` files in `code/pyapp/icons` from `icon.png` and the bundled overlays; asks per icon before replacing an `.ico` it did not make (`generated/auto_generated_icons.json`). |

### `scripts/runtime/`: the running app

| File | Purpose |
| --- | --- |
| `bg_watchdog.py` | Owns one run: job object, registry, console appearance, log, starts the wrapper, copies output, hands the outcome to `process_exit.py`. |
| `run_setup.py` | What the watchdog starts the app with: working folder, interpreter, environment variables, the wrapper's configuration. |
| `run_control.py` | What ends or hides a running app: the tray's Stop, the time limit, "Minimize to tray", a closed window. |
| `run_outcome.py` | How a run ended (exit mode, the note in the log) and what stays in the log folder. |
| `script_wrapper.py` | Runs inside the app Python: clean environment, `sys.argv` like `python main.py`, main-script folder first on `sys.path` followed by the code folder, logging and prefixes, runs `main.py`, writes the result and traceback report. |
| `_pyapp.py` | The protocol shared by wrapper and watchdog (traceback reports, the installed packages for crash logs). Imported in the app process as the top-level module `_pyapp`, a name that cannot shadow the app's modules. |
| `_pyapp_output.py` | The print, input and log prefixes and the split of printed output into console, log and memory. Compiled apps use it too. |
| `_pyapp_exit.py` | The exit codes shared by the wrapper, the watchdog and `process_exit.py`. |
| `browser_host.py` | The browser terminal start: binds the port, opens the page, runs `browser_terminal` (see [above](#starting-in-the-browser)). |
| `process_exit.py` | Completion handling per outcome; missing-package menu and restart. |
| `send_ctrl_c.py` | Helper that attaches to another console and sends Ctrl+C (graceful Stop of console apps). |

### `scripts/`: shared code

| File | Purpose |
| --- | --- |
| `startup_profile.py` | Measures one terminal launch from bootstrap to the first observed app window. |
| `entrypoint.py` | Runs every tool with one error, exit-code and "Press Enter" policy (`fail_message`, `pause_on_success`). |
| `errors.py` | `SettingsError`, `SetupError`, `LaunchCancelled`, and the message for a missing Git. |
| `diagnostics.py` | Records deliberately ignored errors in `tmp/diagnostics.log`. |
| `console_tools.py` | Message styles, prompts, console title/icon/colors/taskbar identity, minimize/foreground, opening files in the editor. |
| `launcher_ui.py` | Launcher-level appearance (settings colors), tracebacks of tools, log paths, Stop of running instances. |
| `banner.py` | Reads the banner font and prints the ASCII-art program name in `BANNER_COLORS`, with `app_version` below it; Setup and the developer tools reveal it from left to right. |
| `traceback_render.py` | Turns traceback reports into colored or plain text. |
| `runtime_state.py` | The instance registry (one record per running copy), stop requests and graceful close, the app's clean environment, unique log names. |
| `instance_policy.py` | What to do when the app is already running: the dialog with the choices `instance_policy` allows (show, open another one, restart). |
| `browser_links.py` | The browser terminal's stable address and its start link (`<name>://start`). |
| `hidden_caches.py` | Gives `__pycache__`, `.ruff_cache`, `.pytest_cache` and `.mypy_cache` in the project root, `code`, `code/pyapp` and the test folders the hidden attribute; run by Setup, every start and after each run. |
| `import_finder.py` | `standalone/find_imports.py` with the launcher's defaults: the app's code folder (not `pyapp/`), the project environment, `data/import_to_package.txt`. |

### `scripts/settings/`: the settings

| File | Purpose |
| --- | --- |
| `config.py` | Loads `developer_settings.py` (filling in defaults for missing settings) and answers questions about its values. |
| `settings_validation.py` | Checks every setting (all problems at once, with allowed values) and the `[bootstrap]` rules. |
| `settings_defaults.py` | Compare template settings in working files, the staged Git index or pushed commit tips without executing or modifying settings. |
| `settings_edit.py` | Changes single values in `developer_settings.py` and keeps the rest of the file. |

### `scripts/app_api/`: behind `app_api.py`

| File | Purpose |
| --- | --- |
| `app_api_support.py` | The machinery behind `app_api.py`: finding the app's window, the taskbar (ITaskbarList3), the restart helper, forwarded starts. Not part of the public contract. |
| `app_api_jobs.py` | The longer jobs behind `app_api.py`: notifications, crash logs of caught errors, the places of saved files. Not part of the public contract. |
| `app_data.py` | Where the app's settings and saved files are, and which shipped defaults they start from. |

### `scripts/compiled/`: inside a compiled app

These modules are part of every Windows EXE; `dev_tools/compiling/build_parts.py` writes the code that calls them (`build_code.py`).

| File | Purpose |
| --- | --- |
| `lifecycle.py` | Single-instance focus, Stop, restart, restarts after a crash, `execution_timeout_seconds` and the second process that reads the exit code after `raise SystemExit(...)`; uses the outer executable's path. |
| `extras.py` | Settings that Windows EXEs apply themselves: sleep, start at sign-in, what happens at the end (`on_success`, `on_failure`, `on_ctrl_c`), the variable values of a crash, and the taskbar menu's icons and actions. |
| `console.py` | The EXE's own console window: colors, banner, window options, print and log prefixes, and the result it shows at the end. |
| `update.py` | Installs a newer release: downloads its `.exe`, compares the checksum and lets the new version replace the old file. |

### `scripts/desktop/`: Windows desktop integration

| File | Purpose |
| --- | --- |
| `terminal_window.py` | Native terminal alpha, caption buttons, always-on-top and supported close policies; identifies a dedicated WT window by a temporary random title. |
| `taskbar_status.py` | When the native terminal shows taskbar activity, green/red completion and attention flashing (from the settings), and the validated window-handle handoff. |
| `app_window_settings.py` | The app's own windows, whatever GUI framework made them: the project icon and name instead of a default icon and title, the last window placement (applied when Windows creates the window), the title bar color; without a terminal also `start_window` on the first window and the taskbar animation. |
| `windows_focus.py` | Finds and activates the windows of a running instance, also one that is hidden in the system tray. |
| `win_notifications.py` | Silent Windows toasts through a fixed PowerShell WinRT script, escaped plain-text XML, per-outcome switches/templates and blocked-notification diagnostics. Clicking opens the crash log or log; one tag, so a new toast replaces the last. |
| `download_mark.py` | Setup: removes the download mark (Zone.Identifier stream) from the project's scripts and programs, so Windows does not warn before them. |
| `shortcuts.py` | The launcher's shortcuts: which ones, their targets, icons and taskbar identity, the record of created shortcuts, removal of stale ones. |
| `batch_shortcuts.py` | Optional matching `.cmd` entry points with app arguments; preserves unrelated files. |
| `splash.py` | The launcher's side of the startup splash: when to show it, the icon (decided from the file's bytes, without decoding), this start's line of `splash_screen_messages` and `app_version`; starts `standalone/splash.py` as its own process. |

### `scripts/github/`: what talks to or about GitHub

| File | Purpose |
| --- | --- |
| `app_hooks.py` | Points the app's Git repository at `data/git_hooks/` (`git_hooks` in the settings); `pyapp_tools/src/run_app_hooks.py` runs the chosen checks. |
| `app_workflows.py` | The GitHub Actions an app can switch on (`github_actions` in the settings); Setup copies them from `data/workflows/`. |
| `package_updates_issue.py` | Runs only in the workflow `updates.yml` (`"updates-monthly"`): opens, updates or closes the one issue with newer package versions from `list-packages --updates-report`. |
| `issues.py` | `github_repository`: the app's GitHub repository (found in the git remote `origin` when empty) or issue form; the address of a prefilled problem report or feature request (none when `problem_reports` / `feature_requests` is off); the repository for update checks. |
| `template_workflows.py` | Removes the template's own `.github/workflows/pyapp-template-*.yml`, `.github/CONTRIBUTING.md` and `.github/SECURITY.md` from an app, each only when unchanged; the workflows also only while the app has added none. |
| `app_update.py` | `check_for_app_updates`: in the app's process, on a background thread, asks GitHub at most once a day for a release newer than `app_version` and shows one Windows notification per version (a click opens the release page); state in `tmp/app_update_check.json`. |
| `downloads.py` | Opens a file or an answer from GitHub for `update-app` and `update-launcher`, with one clear error message. |
| `update_check.py` | `check_for_launcher_updates`: asks GitHub at most once a day for a newer launcher release and tells the developer in Setup and the developer menu; choices are stored in `tmp/update_check.json`, never in the settings. |

### `scripts/standalone/`: copyable modules

Files in [`scripts/standalone/`](scripts/standalone/README.md) work without the launcher: standard
library only, no launcher imports, other files of that folder only by relative import and named in
the docstring (a test enforces it), so they can be copied into other projects. Their launcher
wiring lives in the module that uses them.

| File | Purpose |
| --- | --- |
| `com_tools.py` | Minimal COM helpers with `ctypes` (GUIDs, property store, AppUserModelID). |
| `app_files.py` | Replaces the files of one app release with those of another, with a backup, rollback and restore (`update-app`). Each backup has a copy. |
| `file_tools.py` | Cross-process `FileLock` (released by the system after a crash), atomic JSON writes, safe folder removal (junction-aware), path helpers, file-name sanitizing. |
| `find_imports.py` | Offline import finder: scans a folder with `ast`, drops the standard library and local modules, maps imports to PyPI names (installed metadata, then a mapping, else a guess); imports guarded by `try/except ImportError` are optional. |
| `image_tools.py` | PNG checks and multi-size ICO generation through Windows' own WPF (no Pillow). |
| `processes.py` | Process identities safe against reused PIDs, process trees, job objects (Stop ends a whole job), tree termination without a job, interpreter-crash exit codes. |
| `power.py` | Per-thread system/display idle-timer requests, released at app completion. |
| `python_request.py` | `python_version` ranges and loose requests: what uv gets, what `.python-version` records, when the setting still matches it. |
| `shortcut_files.py` | Writes `.lnk` files via COM: target, arguments, icon, "Start in", window mode, AppUserModelID. |
| `splash.py` | The splash window: card, gradient title, version, loading bar and a turning glow in a per-pixel-alpha layered window (Tk and ctypes). |
| `clipboard.py` | Puts text on the Windows clipboard (the crash window's copy, `pyapp_api.report_issue`). |
| `leak_patterns.py` | Secrets and personal data in text, and text with them removed; shared by the leak check and issue reports. |
| `jump_list.py` | The tasks in a taskbar button's right-click menu (jump list) for one AppUserModelID, via COM. |
| `app_jump_list.py` | Lets a program write its own jump list when it starts; compiled apps get it through `dev_tools/compiling/build_parts.py`. |
| `app_logs.py` | Logs, crash logs and the crash message of a program without the launcher, e.g. a compiled app. |
| `app_update_hint.py` | Finds a newer GitHub release of a compiled app and offers to install it or to open its page; also the version comparison of all update checks. |
| `app_splash.py` | Closes the start picture of a compiled single-file app when its first window shows. |
| `app_icon.py` | Gives the windows of a compiled app the icon of its `.exe`, unless the app sets one itself. |
| `app_uninstall.py` | Removes a compiled app after a question that lists its files (`pyapp_api.uninstall`): a copy of the `.exe` waits until the app is closed and uses the Recycle Bin. |
| `text_dialog.py` | A question or message whose text can be selected and copied, without a GUI toolkit. |
| `app_packages.py` | Lets a compiled app install packages into `%LOCALAPPDATA%` while it runs and delete them again (`pyapp_api.add_packages`). |
| `system_tray.py` | Minimize-to-tray for any window: tray icon, a notification on minimize until the window was restored once, Restore/Stop menu, Explorer recovery and icon cleanup. |
| `taskbar.py` | ITaskbarList3 progress states (running animation, full green/red, clear) and FlashWindowEx attention for any window. |
| `launcher_swap.py` | Swaps a folder for a prepared new version once a process has ended, keeping the old one as a backup (`update-launcher`). |

### `scripts/dev_tools/`: the developer tools

| File | Purpose |
| --- | --- |
| `main.py` | Entry point of all dev tools: the command table, the menu, `NO_PAUSE`. |
| `common.py` | Shared helpers of the dev tools (`confirm`, `prepare`, requirement names). |
| `packages.py` | add, remove, upgrade, sync, find imports, package terminal, export requirements. |
| `package_list.py` | list-packages: the main packages and what they need, and what differs from `uv.lock`. |
| `package_files.py` | Package lists from other tools (`requirements.txt`, `pyproject.toml`, `Pipfile`, ...) in the code folder: Setup's and `package-files`' question. |
| `pyproject_import.py` | What else `package-files` takes over: `requires-python`, name, version, dependency groups, sources, package indexes, and the tested versions from lock files. |
| `python_versions.py` | change-python, update-python. |
| `self_contained.py` | make-self-contained, undo-self-contained. |
| `release_app.py` | release-app: version, changelog date, commit and tag of an app's release; never pushes. |
| `app_checks.py`, `app_tests.py` | check-ruff, check-pyrefly, check-ruff-pyrefly, run-tests and test-preview. |
| `suite_runner.py` | Selects pytest markers or unittest methods in the app interpreter and writes the failed tests to GitHub's summary page. |
| `pytest_plugin/pyapp_test_suite.py` | The same selection in the worker processes of parallel tests. |
| `migration.py` | check-migration, also once from Setup. |
| `import_times.py` | import-times: the slowest imports at the app's start. |
| `named_modules.py` | Finds the app's own modules that its code loads by name, which compilers miss. |
| `update_app.py` | update-app: another release of the app, newer or older, and undo. |
| `update_launcher.py` | update-launcher: download, compare and swap in a newer `DONT_CHANGE`. |
| `housekeeping.py` | clean, remove-shortcuts, status, test. |

### `scripts/dev_tools/compiling/`: builds

Not named `build`: Ruff skips folders with that name.

| File | Purpose |
| --- | --- |
| `compilation.py` | Managed-Python app syntax validation, explicit Nuitka and PyInstaller build variants, the start test. |
| `build_output.py` | The folders of the builds: names, what happens when a build already exists, cleanup of the launcher's own output only. |
| `build_tools.py` | Installs Nuitka or PyInstaller for one build outside the app's environment; makes LTO work with zig. |
| `compile_presets.py` | Reads, validates and lists the compilation presets and build settings. |
| `build_parts.py` | What a compiled app gets from the launcher: logs, splash screen, license texts, taskbar menu, console window, end actions and updates. |
| `build_code.py` | The code that `build_parts.py` fills in and adds to the build: the package started before the main script, and compiler hooks. |
| `build_jump_list.py` | The entries of a compiled app's taskbar menu (`jump_list` in `compilation/modifiable_presets.json`). |
| `build_size.py` | The largest packages in a finished build, from the compilers' own reports. |
| `build_hints.py` | The line for the build settings if a compiled app misses a module or file. |
| `license_texts.py` | Collects the license texts of Python and the packages for a build; runs in the app's Python. |
| `linux_build.py`, `linux_worker.py` | Linux builds and test-linux in WSL Ubuntu; the worker runs inside Linux and imports nothing of the launcher. |

### `scripts/env/`: uv, Python and the environment

| File | Purpose |
| --- | --- |
| `uv.py` | Which uv to use, its environment variables (also `UV_INDEX` from `package_indexes`), running it. |
| `pythons.py` | Finding and installing Pythons with uv; `pyapp/generated/.python-version`. |
| `pyproject.py` | The generated `pyproject.toml`: render, parse, reconcile with `packages`. |
| `pypy_check.py` | Before `change-python` to PyPy: which installed packages have no PyPy or pure-Python wheel in `uv.lock`. |
| `venv.py` | `ensure_environment()`, the fast-path stamp, building/re-linking `.venv`, lock and sync, Python switches, package actions, the package terminal. |

### Data, tools and tests

| Path | Purpose |
| --- | --- |
| `data/developer_settings_default.py` | The settings file this version ships with: defaults for settings a project's `developer_settings.py` lacks (see [Versions](#versions)). Read with `ast`, never imported. |
| `data/import_to_package.txt` | Import name → PyPI name for about 2,500 packages whose names differ; generated by `pyapp_tools/maintain/make_import_map.bat`. Your own pairs can be added at the end. |
| `data/files/` | A copy of every file Git tracks outside `DONT_CHANGE` except the `.ico` files, for `Create missing project files.cmd`. Generated by `pyapp_tools/maintain/update_project_files.bat`; `check_all` and `test_project_files.py` fail in the template when it is out of date. Not checked by Ruff or Pyrefly. Do not edit by hand. |
| `data/protected_baseline.json` | The `PROTECTED_*` lists of `pyapp_settings.py` as of the last release, saved by `pyapp_tools/release`. Until the next MAJOR version, `pyapp_tools/tests/src/test_template_contract.py` (also run before each commit) refuses to take an entry off. Do not edit by hand. |
| `data/workflows/` | The GitHub Actions an app can switch on with `github_actions` or scheduled `test_runs`. |
| `data/gitleaks.toml` | Gitleaks settings of the leak check workflow: skips three launcher files with sample keys. An app's own `.gitleaks.toml` in the project folder replaces it. |
| `data/git_hooks/` | The app's Git hooks (`pre-commit`, `pre-push`, `run_hook.sh`): checks from `git_hooks` and `test_runs`, then `code/git_hooks/` and `.git/hooks/`. LF line endings. |
| `data/licenses/` | GPL and LGPL texts for builds whose packages name these licenses without including them. They do not apply to the launcher. |
| `data/fonts/` | Banner font, an original drawing made for this project (see [Licensing](#licensing)). |
| `data/icons/` | Bundled default PNGs: the default base image (used when the project's `icon.png` in `code/pyapp/icons` is missing or unchanged) and the overlays. The standalone jump list ICOs sit alongside their source PNGs. Project shortcuts use the same pictures as overlays, on `symbol_tile.png`. How to change the icons is in `code/pyapp/icons/README.md` (`run.bat icons-help` opens it). |
| `pyapp_tools/` | Development tools and the regression tests ([tests/README.md](pyapp_tools/tests/README.md)) for the launcher itself, `.bat` files whose code is in `pyapp_tools/src`: `checks`, `inspect`, `maintain` and the template's Git hooks; see [pyapp_tools/README.md](pyapp_tools/README.md). The launcher never uses them, except the app checks and app Git hooks. |

The template README loads its demo and terminal screenshot from the
[media branch](https://github.com/FlorianLindinger/PyApp-Template/tree/media).
Keep future README images there to leave them out of launcher updates.

## Versions

`LAUNCHER_VERSION` in `pyapp_settings.py` is the version of this folder. It follows
Semantic Versioning, and each part also says what an update takes:

| Part | Means | Update by |
| --- | --- | --- |
| **PATCH** (1.0.**1**) | bug fixes and minor improvements (wording, speed, small fixes of behavior) | replacing the `DONT_CHANGE` folder |
| **MINOR** (1.**1**.0) | new features, nothing breaks | replacing `DONT_CHANGE`; new optional files outside it (e.g. a new dev tool `.cmd`) may be copied |
| **MAJOR** (**2**.0.0) | something breaks (a setting renamed or removed, a file moved) | replacing `DONT_CHANGE` and following the steps in `CHANGELOG.md` |

New settings never break an update: when a project's `developer_settings.py` lacks a setting,
the launcher uses its value from `data/developer_settings_default.py` (a copy of the settings
file this version ships with) and says so once; expressions like `f"{program_name}"` use the
project's own values. The dev tools that change a setting add a missing one to the file. The
bootstrap's fallbacks in `resolve_runtime.py` are the same values (checked by the tests).

The newest heading in `CHANGELOG.md` names the same version (also checked by the tests);
releases are tagged `v<version>` on GitHub. The command `pyapp-template` on PyPI has the same version
([its rules](docs/RELEASE_CHECKLIST.md#publishing-the-cli-on-pypi)). Setup and the `status` dev tool show the version.

## Tests, linting and type checking

- **Tests** (offline, standard library only): `python pyapp_tools/tests/src/run_regressions.py -j 0` runs all
  of them in parallel; a group name (`app`, `setup`, `browser`, `git`, `tools`, `files`, `slow`)
  runs one group. `pyapp_tools/tests/run_all.bat` and `run_<group>.bat` do the same by
  double-click. `test_windows.py` runs on Windows only. [pyapp_tools/tests/README.md](pyapp_tools/tests/README.md) lists the
  groups and what each file covers. The browser terminal's page has its own tests:
  `node --test browser_terminal/tests/test_web.cjs`. The toolkit's tests need PySide6:
  `pyapp_tools/checks/single/test_toolkit.bat` gets it through uv.
- **Lint, format and types:** `python pyapp_tools/src/verify_launcher.py` runs Ruff and Pyrefly
  with this folder's `ruff.toml` and `pyrefly.toml`, which apply here only (the app's own code
  keeps the developer's settings); `--fix` applies Ruff's safe fixes and formatting first.
  `BLE001` permits catch-all excepts around cosmetic steps; other reviewed exceptions are
  documented beside narrow `noqa` directives, including Windows path behavior on Python 3.8.
- Pyrefly uses its strict preset and targets Python 3.8. Overrides carry individual
  `missing-override-decorator` suppressions, because `typing.override` needs Python 3.12 and the
  launcher stays standard-library-only.

## Licensing

Everything here is MIT, including the banner font in `data/fonts`. The bundled xterm.js files in
`browser_terminal/web` are MIT as well, with their own copyright notice. See [LICENSE.md](LICENSE.md).
