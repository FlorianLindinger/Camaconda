<div align="center">

<img src="code/pyapp/icons/icon.ico" alt="App icon" width="96">

# PyApp-Template

**Ship a Python script or GUI as a real Windows app: shortcuts, an icon, crash reports and a pinned Python, without compiling anything.**

![Platform: Windows 11](https://img.shields.io/badge/platform-Windows%2011-0078D4)
![Python 3.8+](https://img.shields.io/badge/python-3.8%2B-3776AB)
![Powered by uv](https://img.shields.io/badge/powered%20by-uv-DE5FE9)
![License: MIT](https://img.shields.io/badge/license-MIT-2EA44F)

</div>

You write `main.py` and list your packages. PyApp-Template gives the people using it a folder with
double-clickable shortcuts that carry your app's name and icon. On first start, [uv](https://docs.astral.sh/uv/)
provides the exact Python and locked package versions you chose, and uv installs itself if it is
missing. The people using your app need no Python knowledge: nobody installs Python, activates an
environment or types a command. Everything a script usually lacks comes with it: log files, readable
crash reports instead of a vanishing window, a Stop button, one clean taskbar entry, and a terminal
that can run in a browser tab.

- [Why PyApp-Template](#why-pyapp-template)
- [Quick start](#quick-start)
- [Move an existing app](#move-an-existing-app)
- [Building your app](#building-your-app)
- [The browser terminal](#the-browser-terminal)
- [Shipping your app](#shipping-your-app)
- [Reference](#reference): shortcuts, settings, logs, dev tools, what it changes on your PC, troubleshooting
- [Project layout](#project-layout): the folders and updating the template; how it works is in the
  [launcher documentation](code/pyapp/DONT_CHANGE/README.md)

## Why PyApp-Template

There are three usual ways to give a Python program to someone else. Each leaves a gap that
PyApp-Template is built to close.

| | Run the script<br><sub>`python main.py`, `uv run`</sub> | Freeze it into an `.exe`<br><sub>PyInstaller, Nuitka, cx_Freeze</sub> | **PyApp-Template** |
| --- | --- | --- | --- |
| **What users must know or do** | Install Python and the packages, then use a terminal | Nothing: double-click the `.exe` | Nothing: double-click Setup once, then a shortcut; uv, Python and packages install themselves |
| **Python on the target PC** | Must be installed and on PATH | Bundled | Provided automatically, or bundled for offline use |
| **Admin rights** | Not needed for a per-user Python, but company PCs often block installers | Not needed, unless an installer is used | Never needed: uv, Python and packages install for the current Windows user only |
| **Same packages everywhere** | Only if you manage it | Frozen at build time | Locked in `uv.lock`, installed exactly |
| **Disk space for several apps** | Shared Python, but package versions can clash | Every app carries its own copy of Python and its packages: from about 10 MB to several hundred MB each | One Python and uv's package cache shared by all apps, while each keeps its own locked versions; fully self-contained only if you choose to |
| **After changing the code** | Restart | Rebuild, then redistribute | Restart |
| **Changing Python or packages** | By hand, on every PC | Rebuild, then redistribute | Change a setting; every PC follows on its next start |
| **Shipping an update** | Users copy new files and update packages themselves | Send a new `.exe` to everyone | `git pull` or copy the changed files; new packages install on the next start |
| **Sharing through Git** | Write your own `.gitignore`; a committed `.venv` breaks on other PCs, so everyone rebuilds it by hand | The `.exe` and build folders do not belong in Git; share it as a release download | Ready: `.gitignore` keeps environments, Python and machine-specific files out and the lock file in; recipients just run Setup |
| **Licenses of what you share** | Only your own, if you add one | The `.exe` bundles Python and every package; their license texts are yours to collect and ship | Set up: `LICENSE.md` with a placeholder for yours and the launcher's MIT terms; a Git share bundles no third-party code, and a self-contained folder keeps each package's license files |
| **Build step and its surprises** | None | Hidden imports, data files, DLLs to configure | None |
| **Multiprocessing, subprocesses** | Work as usual | Need `freeze_support()`; `sys.executable` is the app, not Python | Work as usual: it is a normal Python environment |
| **Antivirus warnings** | Rare | Common for small or unsigned builds | Rare: plain Python files and the official interpreter |
| **Start-up time** | Fast | Slow for one-file builds (unpacked on every start) | Fast after the first run |
| **How people start it** | A command or a `.py` file | The `.exe` | Shortcuts in the folder, Start Menu or desktop |
| **Settings for the people using it** | Edit the code, or write your own config file and loader | Write your own config file, loader and a way to find it | `code/settings.py`, opened by the *(Settings)* shortcut; your code reads it with `import settings` |
| **Name, icon, taskbar group** | Python's or the terminal's | Name and icon | Yours, in every window and on the taskbar; every icon size made from one image, crisp down to 16 px |
| **Pinned to the taskbar** | The running app often does not join its pin: a console app joins Windows Terminal's button, and a GUI started through `cmd` gets a button of its own. A shortcut to a `.bat` cannot be pinned | A GUI joins its pin; a console app joins Windows Terminal's button | The running app joins its pin, console included, and stays there after a crash; each start shortcut can be pinned on its own |
| **Right-click on the taskbar button** (jump list) | Only Windows' own entries (pin, close), and those of `python.exe` or the terminal | Only Windows' own entries, unless you write the jump list yourself through Windows' COM interfaces | The other ways to start it, settings, the app's main script, logs, crash logs, the project folder, Stop, and reporting a problem or requesting a feature; chosen with `taskbar_jump_list` |
| **Console window or not** | With one: an extra window for every app, cluttering the taskbar and easy to close by accident. Without (`pythonw`): prints and errors are lost | The same choice, fixed at build time; without a console, errors show in a bare dialog, if at all | Both, as separate shortcuts. Without a console, prints still go to a log, and a window opens only when the app fails |
| **When it crashes** | The window may vanish with the error | The window vanishes | It stays open with a readable report and a crash log |
| **Tracebacks** | Full, with source lines | Often without source lines | Full, colored, with source lines; file paths are clickable in the browser terminal |
| **Missing package** | `ModuleNotFoundError` | Rebuild | Offers to install it and restart |
| **Started twice / stopping** | Runs twice; Ctrl+C or close | Runs twice; close | Allow, focus, prevent, replace or ask; Stop ends the whole process tree |
| **Logs** | Only what you write yourself; prints are lost without a console | The same | Every print goes to a dated log automatically, also without a console |
| **Windows notifications** | Need a package, and appear under Python's name or not at all | Need a package and an app ID set up by hand | `pyapp_api.notify()` with the app's name and icon; optional on success or failure |
| **Minimize or close to the tray** | Needs a tray package and your own code | The same | One setting or `pyapp_api.minimize_to_tray()` / `close_to_tray()`, for the console and any GUI framework, with a notice where the window went |
| **Ending gracefully** | Ctrl+C or closing the window kills it | Closing kills it | `on_stop` lets the app save on Stop, close, sign-out or shutdown |
| **Bug reports from users** | Users copy the error themselves | Usually nothing to copy | A crash offers to copy the report or open a prefilled GitHub issue, with secrets and personal data removed |
| **Updates for you (the developer)** | – | – | `update-launcher` shows the changes and swaps the launcher, with a backup |
| **Users can read and fix the code** | Yes | No | Yes, it is plain source |

**Choose a different tool when** you must hide your source code, need a single file, or target macOS
or Linux: then freeze it, or package it with [Briefcase](https://briefcase.readthedocs.io/). For a
command-line tool for other developers, `uv tool install` or `pipx` is simpler. PyApp-Template is for
the case in between: a Windows app for people who should not need to know it is Python, built by
someone who wants to keep working on the code.

### For you, building the app

**No build step.** Your code runs as plain Python, so there are no hidden imports, data files or
DLLs to configure, and a change needs only a restart. Your editor, debugger and tools work as usual.

**Python and packages are settings.** Name the Python version and the packages in
`developer_settings.py`; `uv.lock` pins the exact versions and every PC installs them on its next
start. A change of Python version can be undone, and the new environment replaces the old one only
once it works.

**Errors you can read.** Tracebacks are colored, show the failing lines of your code with context,
hide the launcher's own frames, and include chained exceptions, notes and exception groups. Hard
interpreter crashes, `sys.exit(1)` and errors in worker threads are reported too.

**Logs that catch everything.** Each run writes a log with your prints and inputs, including the
output of native code and child processes; after a hard crash, the raw output of its last moments
is kept as well.

**Problem reports and feature requests.** `pyapp_api.report_issue("bug")` (or `"feature"`, or
`"either"`) opens a prefilled issue in the browser: by default on the GitHub repository of the project's git
remote. A problem report includes the app's last printed lines, kept in memory also when logs are off,
with secrets, home folders, e-mail addresses and the PC's and user's names removed; the full report
goes to the clipboard or a file to drag in, with the app's packages and their versions. A bug
report's version field gets the app's and the launcher's version, Python and Windows; so does the
crash window's issue link. The user sees everything before sending. The taskbar jump list offers
the same as *Report a problem* and *Request a feature*, and `code/pyapp/report` has a `.cmd` for
each, also for reporting problems of PyApp-Template itself. When the error is in the launcher's
own code, the crash window also offers to report it to PyApp-Template.

**Helpers instead of Windows API code.** `import pyapp_api` gives your app notifications (a regular
one that stays in the notification center, or `via="tray"` for short news without any setup), taskbar
progress, flashing, dialogs, minimize or close to the tray, a question before closing (`confirm_close`,
or your own decision with `on_close`; `close_behavior()` reads it back), the number of running copies
(`instance_count`), buttons that open the logs (`open_log`, `open_crash_logs`), `on_stop` for saving
when the app is stopped or Windows signs out or shuts down, keeping the PC awake, restarts, and
`check_for_update("you/your-app", version)`, which tells you about a newer GitHub release. Every
function also works, or quietly does nothing, without the launcher. [All functions](#the-pyapp_api-helpers).

**Ready to share.** `.gitignore` keeps environments and machine-specific files out of Git, the
license files are set up, and updates reach users through `git pull` or copied files. With
`app_version` set, the people using the app get a Windows notification once per newer release on
`github_repository` (`check_for_app_updates`, on by default; checked at most once a day, in the background).
Updating the template itself means replacing one folder.

### For the people using it

**Nothing to install or know.** They run Setup once, then double-click a shortcut. uv, Python and
the packages install themselves, for their Windows user only, without admin rights.

**A real app.** Shortcuts in the folder and the Start Menu, and one taskbar entry with your app's
name and icon. A script started from a batch file can leave the taskbar with a batch window, a
Python console and your app, all with default names and icons.

<p align="center">
  <img src="code/pyapp/DONT_CHANGE/data/readme_resources/taskbar-comparison.png" alt="Taskbar comparison. Before: three entries for a batch window, a terminal and an app with a default icon and name. With PyApp-Template: a single entry named My App with its own icon. After a crash: one entry named Failure, with the terminal showing the error." width="620">
</p>

**No console, no lost errors.** The *(No-Terminal)* shortcut, for GUI apps, shows no console while
the app runs, and everything it prints still goes to the log. If the app fails, a window opens with
the full error and a crash log is written. If it ends normally, nothing appears.

**Your icon and name on any GUI, without code.** Windows that still show their framework's default
icon (Tk's feather, the Python icon) or title (`tk`, `python`) get your app's icon and name, whether
they come from Tkinter, Qt, wx or anything else; an icon or title your app sets itself is kept. The
app's window also reopens where, and as large as, it was last closed, and gets a dark title bar (or
light, or as Windows' app mode says). Without a terminal, the app's own window also starts minimized
or maximized as the settings say, and shows the taskbar's running animation.

**No vanishing windows.** After a crash, the window stays open with a readable report, and the
*(STOP)* shortcut ends every running instance. If you want, the app restarts itself after a crash
(`restart_after_crash`).

**A taskbar jump list.** Right-click the app's taskbar button or pinned shortcut: its jump list starts
the app the other ways (without a terminal, in the browser) and, below a line, opens the settings, the
logs, the crash logs, the project folder or your app's own folder, hides the window into the system tray, or stops the app (`taskbar_jump_list`).

**Notifications without a Start Menu entry.** The app is registered with Windows by Setup, or by its
first notification in a copied folder, so notifications show with its name and icon even when
`start_menu_shortcuts` is off.

**One taskbar entry that knows the app.** Every window of the app, also those of its child
processes, groups under the pinned shortcut, and pinning a running window pins the shortcut.
The app's window can close into the tray instead of ending the app (`close_app_window_to_tray`).

**A terminal in the browser, if they like.** See [the browser terminal](#the-browser-terminal): sharp
text, search, saving the output, clickable file paths and notifications, with the same real console
underneath.

**Settings without touching the code.** Put the options people may change in `code/settings.py`,
with a comment for each. The *(Settings)* shortcut opens that file in VS Code or Notepad, and your
app reads the values with `import settings` on its next start. Prefer another format, such as JSON
or TOML? Point `user_settings_path` at that file and the shortcut opens it instead.

## Quick start

**You need:** Windows 11 (x64) and an internet connection for the first setup. Python is not required.
Windows 10 should work too (the browser terminal needs version 1809 or newer), but it is not tested yet.

1. Clone or [download](../../archive/refs/heads/main.zip) this repository. If Windows shows
   "Windows protected your PC" when you start Setup, choose **More info**, then **Run anyway**.
   To avoid it, right-click the downloaded zip before extracting it, choose **Properties**, tick
   **Unblock** and click **OK**. A Git clone never gets the warning, and Setup removes it from the
   folder's other scripts.
2. Optional: set `program_name` and `python_version` in `code/pyapp/developer_settings.py`.
3. Run **`Setup - run first and after moving folder.cmd`**.
4. Start the example app with the new **PyApp-Template** shortcut (it is named after `program_name`).
5. Replace `code/main.py` with your own code.

Setup creates the shortcuts in the project folder and the Start Menu. **Run it again after moving or
renaming the folder**, and pin the new shortcut if you had pinned the old one. The Python
environment adapts to a new location by itself.

## Move an existing app

To give an app you already have the launcher, copy these from this repository into its folder:

- `code/pyapp/` (the launcher in `DONT_CHANGE`, your settings, icons and dev tools), `code/pyapp_api.py`,
  `Setup - run first and after moving folder.cmd` and `.gitattributes`;
- `LICENSE.md` and `.gitignore` from `code/pyapp/DONT_CHANGE/data/project_files/`: put your own license
  text into section 1 of `LICENSE.md` and your own ignore rules into the app section of `.gitignore`.

Then, in `code/pyapp/developer_settings.py`:

| Setting | What to set |
| --- | --- |
| `program_name`, `app_version` | The app's name (shortcuts, window titles) and version |
| `main_script_path` | The script that starts the app, relative to `code/pyapp`, e.g. `"..\\src\\app.py"` |
| `python_version` | The version the app is tested with. Apps with vendor or native wheels (camera SDKs, CUDA builds) often need an older one than the newest Python. |
| `packages` | Run Setup: it finds a `requirements.txt` or `pyproject.toml` and offers to take its packages (or use `requirements_path`); *find-imports* scans the code for anything missing |
| `user_settings_path`, `open_folder_path` | The file the Settings shortcut opens (`""`: none) and the folder of the Folder shortcut, e.g. where the app saves its results; that shortcut is named after the folder (`<folder>` in `open_folder_shortcut_name`) |

Replace `code/pyapp/icons/icon.png` with the app's icon and run `regenerate icons.cmd` there; the
template's own icons are replaced without a question.

Code changes are usually small:

- **Installing packages from the app** (`pip install` in a subprocess): the launcher's environment
  has no pip. Use `pyapp_api.add_packages(...)`; it returns `False` without the launcher, so keep
  the old way for `python main.py` starts.
- **Ending with `os._exit(code)`**: it skips the launcher's completion report. Code 0 still counts
  as a normal end (the log notes it); any other code shows as an unexpected end.
- **Restarts, notifications, progress, settings files**: see [the pyapp_api helpers](#the-pyapp_api-helpers)
  for what the launcher already offers.

Setup runs the dev tool `check-migration` once and shows what it finds: pip installs from the
app's code, `os._exit()`, tests that `run-tests` would miss, and Ruff/Pyrefly settings that would
check the launcher, which it offers to fix. Run it again any time from the developer tools.
Checkers in the project's own configuration should skip the launcher, which has its own checks:

```toml
[tool.ruff]
extend-exclude = ["code/pyapp"]

[tool.pyrefly]
# Pyrefly's defaults are replaced, not extended: keep them in the list
project-excludes = ["**/node_modules", "**/__pycache__", "**/venv/**", "**/.[!/.]*/**", "code/pyapp/**"]
```

Tests outside `code/tests`: configure pytest (`[tool.pytest.ini_options]` with `testpaths` and
`pythonpath` in `pyproject.toml`); the dev tool `run-tests`, the `"tests"` hook and the `"checks"`
workflow then follow that configuration, with pytest added for the run if it is not in `packages`.

An existing hook setup (pre-commit, Husky) keeps working: hooks in `.git/hooks` run after the
launcher's [Git hooks](#git-hooks), and another tool's `core.hooksPath` is left alone. The launcher's
hooks can also replace it: `"leaks"`, `"ruff"`, `"pyrefly"` (with a `pyrefly-baseline.json`) and
`"tests"`, plus your own checks in `code/git_hooks`. Finally commit
`code/pyapp` including `generated/uv.lock` and `generated/.python-version`, and run Setup.

## Building your app

You normally edit three files:

| File | Purpose |
| --- | --- |
| `code/main.py` | Your application |
| `code/pyapp/developer_settings.py` | Name, Python, packages, logging and behavior. Sorted from important to rarely needed; every setting is explained in it. |
| `code/settings.py` | Optional settings for the people using your app. Read them with `import settings`; the *(Settings)* shortcut opens this file. |

The example `main.py` is a small window with one button per launcher feature: a notification,
a long task with taskbar progress, flashing, a dialog, a handled error, a crash and a restart. It
uses `import pyapp_api` and also runs with plain `python main.py`.
`user_settings_path` in `developer_settings.py` selects the file opened by the Settings shortcut;
its resolved path is available as `USER_SETTINGS_PATH`. It does not change imports or add its
folder to `sys.path`. The launcher and fallback starts always include the `code` folder on the
app's import path, even when the main script is in a subfolder; the main script's folder takes
precedence. This lets a nested entry script use `import settings` for `code/settings.py`.
`use_shortcut_start_folder = True` keeps the starting folder Windows supplies; `False` uses
the main script's folder. `working_directory` overrides this with an absolute path or a path
relative to `developer_settings.py`; `""` preserves the existing behavior.
Setup leaves shortcuts' **Start in** empty, avoiding a saved folder
that becomes stale when a shortcut moves. Windows chooses that initial folder; the launcher
does not locate the shortcut itself. This setting does not affect import order. Adding an
arbitrary settings folder to `sys.path` could let its modules shadow other imports. A Python
settings file itself also executes code when imported; use a data format such as JSON or TOML
when the settings must contain data only.

### Packages

List them in `developer_settings.py`; the next start installs them:

```python
packages = """
requests
numpy>=2
pillow==11.*
"""
```

The block accepts what a `requirements.txt` accepts. Instead of editing it by hand you can:

- use *add* in `code/pyapp/Open Developer Tools Menu.cmd` to add packages by name,
- use *find-imports* there to scan your code offline, review what it found and add what is missing,
- bring a `requirements.txt`, `pyproject.toml`, `Pipfile` or similar into `code`: Setup offers to add its
  packages, install them without recording, use the file as `requirements_path`, or not ask again,
- or just start the app: a missing import offers to add the package and restart.

A package removed from the block stays installed until you run *sync*, which also lists what changed.

### Use the root pyproject.toml as the dependency source

For an app that already declares its dependencies in `pyproject.toml`, set these values
in `code/pyapp/developer_settings.py`. The path is relative to that file.

```python
packages = ""
requirements_path = "../../pyproject.toml"
dependency_groups = ["hardware"]  # [] for the main dependencies alone
```

PyApp reads `[project].dependencies` and the selected names from `[dependency-groups]`
or `[project.optional-dependencies]`. For example, this project installs NumPy and
pypylon with the settings above. It leaves pytest out.

```toml
[project]
name = "measurement"
version = "1.0"
dependencies = ["numpy>=2"]

[dependency-groups]
hardware = ["pypylon"]
tests = ["pytest"]
```

Edit the root file directly, then run `dev sync` and commit the source and
`code/pyapp/generated/uv.lock`. PyApp regenerates its internal project on launch.
It leaves the root project and its lock file alone. Setup skips package import offers.
Commands that edit the package list, including add, remove, clear and import, are
disabled. Project-scope API changes return `False`. Local and temporary installs,
listing, sync and upgrades within the declared limits remain available.

Group includes use `{include-group = "name"}`. Unknown, circular or ambiguous names
are errors. Use static requirement strings. Dynamic dependencies and source overrides
in `[tool.uv.sources]` are unsupported. The launcher reads dependencies only. Keep
Python and index settings in `developer_settings.py`. Python 3.8 to 3.10 support
conventional TOML section headings and arrays of single-line quoted strings. Python
3.11 and later use `tomllib`.

To return to the editable package block, set `requirements_path = ""` and
`dependency_groups = []`, then fill in `packages`. Plain requirements files still
supplement the block.

### Python version

```python
python_version = "3.14"  # newest 3.14.x
python_version = "3.14.6"  # exactly this version
python_version = "3.14t"  # free-threaded build
python_version = ""  # newest stable, chosen once and then kept
python_version = (
    "3.12-3.14"  # newest inside the range (either order), chosen once and then kept
)
```

`">=3.12"` and `"3"` work like a range. Anything uv understands works; for CPython on Windows x64
that means 3.8.2 and newer. Changing it later is safe: a menu lets you keep your package versions,
upgrade them or undo the change, and the new environment replaces the old one only once it works.

**PyPy** works too (tested on PyPy 3.11: Setup, the environment, the app's tests, tkinter, the
no-terminal start and crash reports). Run *change-python* with `pypy@3.11` in the developer tools
(or set `python_version = "pypy@3.11"`, or `"pypy"` for the newest), and uv downloads PyPy like any
other Python. The launcher itself keeps running on CPython; only your app runs on PyPy. For that,
the first start also finds or installs a CPython of the same minor version (where `python_source`
says; with `"system"`, any installed CPython 3.8+). It needs no environment of its own, so the
project still has one `.venv`.
Before switching, consider:

- **Packages:** packages with C code need wheels built for PyPy on Windows (`pp311` on PyPI),
  and many have none. uv then tries to build them, which needs the Visual Studio build tools,
  or the install fails. Pure-Python packages always work.
- **Python version:** PyPy trails CPython (currently 3.11 and 3.12), so the newest syntax and
  standard-library features are missing.
- **Speed:** PyPy's JIT makes long-running pure-Python code much faster, but starts slower, uses
  more memory, and code that mostly calls C extensions (numpy, for example) is often slower. GUI
  apps and apps that mostly wait on files or the network gain little.
- **Cleanup timing:** objects are freed later than in CPython, so a file that is not closed
  explicitly stays open for a while and `__del__` runs late. Use `with` for files and other resources.

Changing back is the same *change-python* step with a CPython version.

### Icons

Replace `code/pyapp/icons/icon.png` with your image and run `regenerate icons.cmd`. It creates
`icon.ico` and all status icons (success, failure, stop, logs, ...) from that one image, each
with every size Windows shows, from 16 to 256 px. The small sizes are not left to Windows' quick
downscaling, which makes thin lines jagged or washed out: 16 to 48 px are averaged in linear light,
so thin bright lines keep their strength, and 16 to 32 px are sharpened a little. Then run Setup
again so the shortcuts pick them up. Your app's windows get `icon.ico` too, without code
(`set_app_window_icon`).

### The pyapp_api helpers

`import pyapp_api` in your code. Every function also runs without the launcher (`python main.py`),
where launcher features do nothing and return a neutral value; the dialogs always work on Windows.
Each function's docstring in [`app_api.py`](code/pyapp/DONT_CHANGE/app_api.py) has the details.

| Function | What it does |
| --- | --- |
| **App lifecycle and settings** | |
| `launched()` | Whether the app was started through the launcher |
| [`runtime_info(include_packages=False)`](#runtime-information) | A snapshot of the app, interpreter, paths and run ID for diagnostics or measurement metadata |
| `instance_count()` | How many copies of the app are running |
| `on_new_start(callback)` | With `instance_policy` `"focus"` or `"prevent"`: receive the arguments and folder of later starts, e.g. a file to open |
| `on_shutdown_requested(callback)` | Start cleanup before Stop, tray Stop or replacement closes the app |
| `set_shutdown_status(message)` | Show cleanup progress in Stop output |
| `shutdown_complete()` | Tell the launcher it can send the usual close request |
| `on_stop(callback)` | Save and clean up when the app is stopped, or Windows signs out or shuts down |
| `on_settings_changed(callback)` | React when the user saves `code/settings.py` |
| `restart()` | End this run and start the app again |
| `keep_awake(display=False)` | Prevent automatic sleep while any block is active. The display stays on while any block requests `display=True`. Enter and exit each block on the same thread. No effect without the launcher. |
| `install_packages(*names, scope="project")` | Install for the project, this installation (`"local"`) or until exact sync (`"temporary"`) |
| `add_packages(...)` / `remove_packages(...)` | Accept the same scopes. Existing calls with `permanent=True` (default) or `False` select project or temporary scope. |
| **Windows and the taskbar** | |
| `bring_to_front()` | Restore the app's window and bring it forward; where Windows refuses, flash its taskbar button |
| `flash()` | Flash the taskbar button until the user switches to the app |
| `set_title(text)` | Set the console window's or browser terminal tab's title |
| `set_progress(fraction, state="normal")` | Progress on the taskbar button; `None` clears it |
| `set_overlay(icon_path, description="")` | A small badge on the taskbar icon; `None` clears it |
| `highlight(color="normal")` | Color the whole taskbar button: `"normal"` (green), `"error"` (red), `"paused"` (yellow); `None` clears it |
| `minimize_to_tray(notify=True)` | Minimizing hides the window in the system tray |
| `close_to_tray(notify=True)` | Closing with X hides the window in the system tray |
| `confirm_close(question)` | Ask before the window closes; `None` stops asking |
| `on_close(callback)` | Your callback decides whether the window may close |
| `close_behavior()` | The current closing settings: question, tray, `confirm_on_close` |
| `reset_window_placement()` | Forget the remembered window position: the next start opens at the default place |
| **Notifications and dialogs** | |
| `notify(title, message="", *, open_path=None, via="toast")` | A Windows notification with the app's name and icon; `via="tray"` for short news without Setup |
| `message_box(text, title=None, *, kind="info")` | An OK dialog |
| `ask_yes_no(question, title=None)` | A Yes/No dialog; `True` for Yes |
| **Logs, problem reports and updates** | |
| `report_error(error=None, note="")` | Write a crash report for an error you caught |
| `open_log()` / `open_crash_logs()` | Open this run's log or the crash log folder |
| `report_issue(kind="either", ...)` | Open a prefilled bug report or feature request, with secrets removed |
| `check_for_update(repository, current_version)` | The newer GitHub release of your app, or `None` |

```python
import pyapp_api

pyapp_api.on_stop(save_everything)          # runs when the app is ended from outside
with pyapp_api.keep_awake():                # the PC does not go to sleep meanwhile
    for done in range(100):
        pyapp_api.set_progress(done / 100)  # progress on the taskbar button
pyapp_api.set_progress(None)
pyapp_api.notify("Export finished", "12 files written")
```

These names stay stable within a major version (`PROTECTED_APP_API_NAMES`).

For long operations, register one callback while the app is running. It runs once on a
background thread. For GUI work, post a task to the UI thread and call `shutdown_complete()`
from that task when the work finishes. Keep the main loop running until then.

```python
def finish_recording():
    pyapp_api.set_shutdown_status("Finishing recording")
    recorder.stop()
    camera.close()
    pyapp_api.shutdown_complete()

pyapp_api.on_shutdown_requested(finish_recording)
```

The listener has `stop_timeout_seconds` to acknowledge Stop automatically. Cleanup then has
up to 30 seconds. Progress messages never reset that limit. Completion or a callback exception
starts the usual window close or Ctrl+C with its own `stop_timeout_seconds` to exit.
Missing either deadline can force termination. Zero skips cleanup. Direct Ctrl+C, Windows
sign-out, shutdown, console close and execution timeouts do not request this extra phase.
Keep `on_stop` handlers short and avoid releasing resources twice.

### Runtime information

```python
import json
import pyapp_api

info = pyapp_api.runtime_info(include_packages=True)
print(info.app_name, info.app_version, info.python_version)
metadata = {"application": info.as_dict()}
print(json.dumps(metadata, indent=2))
```

`runtime_info()` returns a `RuntimeInfo` snapshot. Paths are strings and unavailable
values are `None`. `as_dict()` makes an independent copy suitable for JSON.

| Fields | Meaning |
| --- | --- |
| `app_name`, `app_version` | Configured program name and optional app version |
| `launched`, `launcher_version`, `launch_mode` | Whether the launcher started this run, its version and the mode (`wt`, `conhost`, `browser`, `no_terminal` or `direct`) |
| `python_version`, `python_executable`, `environment_dir` | Running Python version, executable and environment prefix (`sys.prefix`) |
| `project_dir`, `app_dir`, `start_directory` | Project root, `code` folder and original start folder before the launcher changes the working directory |
| `log_path`, `crash_log_dir` | This run's log file and the crash log folder when enabled |
| `instance_id`, `started_at` | Run ID used in the log filename and the time the wrapper registered the app, in ISO 8601 UTC |
| `packages` | Installed distribution names mapped to versions, including local and temporary installs. Omitted from collection by default (`None`). |

With `python main.py`, `launched` is `False` and `launch_mode` is `"direct"`.
The app name and version come from `developer_settings.py`. If it cannot be read,
the name falls back to the script filename without its extension and the version is
`None`. The launcher version, start directory, log paths, run ID and start time are
`None` on direct runs.

### Optional packages for one installation

Use `local` for hardware support that varies between PCs. Install from a worker thread
in a GUI. The call returns `False` on failure or when running without the launcher.

```python
if pyapp_api.install_packages("pypylon", scope="local"):
    from pypylon import pylon
```

| Scope | What persists |
| --- | --- |
| `project` (default) | Requirements in `developer_settings.py` and versions in `uv.lock`, shared with everyone |
| `local` | Requirements in `code/pyapp/generated/local_packages.json`, ignored by Git and restored after sync or environment recreation |
| `temporary` | Only the installed files, until an exact sync or rebuild |

Local requirements can include version limits. For a vendor wheel, pass its file path.
The launcher remembers the absolute path, so keep the wheel there. When updating the app,
preserve the JSON file. The launcher checks local dependencies against the locked project
versions. If a Python change makes a wheel incompatible, the launcher warns and retains
the entry. Install the replacement wheel with the same scope. Use `dev status` to see
remembered requirements and `dev list-packages` to check installed versions.

To forget a package, call `pyapp_api.remove_packages("pypylon", scope="local")`.
The next `dev sync` removes unused files after the app has closed. Packages still required
by the project or another local feature remain installed.

### Talking to the launcher

The launcher passes these environment variables to your app:

| Variable | Value |
| --- | --- |
| `PROGRAM_NAME` | The `program_name` setting |
| `APP_VERSION` | The `app_version` setting, empty if it is not set |
| `ICON_PATH` | Path of the app's `.ico` file |
| `JUMP_LIST_*_ICON_PATH` | Standalone bundled icons, for example `JUMP_LIST_STOP_ICON_PATH` |
| `PROGRAM_HAS_TERMINAL` | `1` if started with a terminal, otherwise `0` |
| `LOG_PATH` | This run's log file, empty if logging is off |
| `APP_ID` | The app's Windows taskbar identity |
| `WDIR_IS_SCRIPT_DIR` | `1` if the working folder is the script's folder, otherwise `0` |
| `CLOSE_AFTER_SUCCESS`, `CLOSE_AFTER_FAILURE` | `1` if the window closes right after that outcome |

Use `os.environ.get`, so your code also runs with plain `python main.py`:

```python
import os

app_name = os.environ.get("PROGRAM_NAME", "My App")
icon_path = os.environ.get("ICON_PATH")  # None without the launcher
```

Taskbar grouping is already set up. To pass your own values, use `main_args` and
`main_environment`.

Qt's own messages, including the reason for a `qFatal()` crash, go to stderr and therefore into the
log; set `QT_FORCE_STDERR_LOGGING` to `"0"` in `main_environment` to turn that off.

### Coding agents

[`AGENTS.md`](AGENTS.md) tells AI coding agents (Codex, Claude Code, Cursor, Copilot and others)
which files to edit, which to leave alone, and how to add packages and run tests with the
launcher's tools instead of `pip`. Extend it with your own app's conventions.

### Readable tracebacks

The launcher shows the failing source line with surrounding context, followed by the error and
run details. These images show output from the actual traceback renderer, with example paths.
When a crash log is written, `Crash log: ...` immediately below the traceback gives its actual
unique filename. Click it in Windows Terminal or the browser terminal to open the file; other
terminals and redirected output show the plain path.

<p align="center">
  <img src="code/pyapp/DONT_CHANGE/data/readme_resources/traceback-source.png" alt="Colored ZeroDivisionError report with source context and the failing line marked." width="960">
</p>

Chained exceptions retain the original error and explain how it led to the final exception:

<p align="center">
  <img src="code/pyapp/DONT_CHANGE/data/readme_resources/traceback-chain.png" alt="Chained ValueError report showing the original conversion error, its direct-cause relationship and the application's explanatory error." width="960">
</p>

## The browser terminal

The **(Browser)** shortcut starts your app with its console in a tab of your default browser
instead of a console window. Your program still runs in a real Windows console (a pseudoconsole),
so `input()`, Ctrl+C, colors, progress bars and everything else behave exactly as in a console
window.

<p align="center">
  <img src="code/pyapp/DONT_CHANGE/data/readme_resources/browser-terminal.png" alt="The browser terminal: timestamped output of a data-fitting program with colored OK and warning lines, a finished progress bar and an input prompt. The search bar is open with the term fit, and its five matches are highlighted." width="760">
</p>

- **Reads like a modern terminal:** sharp text, zoom with Ctrl+wheel or a touchpad pinch, clickable links.
- **Search** with Ctrl+F through the whole output, **save** it as a text file with Ctrl+S.
- **Click a file path** in a traceback, such as `main.py:9`, to open that line in VS Code (or Notepad).
- **New output lights up** for a moment, so a line printed again is easy to tell from an old one.
  Choose whether the view follows new output or stays where you are reading.
- **Notifications** (🔔): when the program ends or fails, once on its next output, or on every output
  (at most once a second), while you are looking elsewhere. Optionally the browser comes to the front when the program asks for input.
- **A stable address you can bookmark**, such as `http://pyapp-template.localhost:25577/<key>/`,
  and a **start link**, `pyapp-template://start`, that starts the program from a bookmark.
  Setup shows both; the ☆ in the page explains how to bookmark them.
- **Copy and paste like Windows Terminal:** Ctrl+C copies a selection and otherwise interrupts,
  Ctrl+V pastes, right-click copies or pastes.
- **Buttons for what the shortcuts open:** the code (✎), the settings (🔧) and the logs (📁), each
  only if its shortcut is enabled, and a button that clears the output (🗑).
- **Info about the run (ⓘ):** the program, Python, environment, project and log paths, the start
  and end time and the exit code, ready to copy into a bug report.
- **A clear end:** when the program ends, its exit code shows in the corner, green for success
  (0) and red otherwise, and the tab title gets a ✓ or ✗.

It is served on `127.0.0.1` only, behind a secret key in the address, and only its own page may
connect. By default, closing the tab ends the program; reloading it does not. `confirm_on_close = "prompt"`
requests the browser's leave-page confirmation (also on reload/navigation; browsers may suppress it).
`"hide"` keeps the program running when the tab closes; reopen its address to reconnect.

The launcher's `close_after_success`, `close_after_failure` and `close_after_keyboard_interrupt`
settings also apply here. With `False`, the report stays until Enter is pressed. When the
launcher exits, the page tries to close its tab. If the browser refuses, the page keeps its
output and shows a completion notice; it does not deliberately clear the output. The tab gets
the configured `[Finished]`, `[Failure]` or `[KeyboardInterrupt]` title and corresponding status icon,
including when it is about to close. The final icon is embedded so it survives server shutdown.
Refreshing after shutdown cannot reload the page because the local server has stopped.

The browser terminal is a self-contained folder (`code/pyapp/DONT_CHANGE/browser_terminal`, standard
library only, with its own tests). Copy it into any project to run console programs in a browser:
`python browser_terminal -- python my_tool.py`. See [its README](code/pyapp/DONT_CHANGE/browser_terminal/README.md).

## Shipping your app

**With Git or a download.** Commit these generated files with your code, then have the recipient
run Setup. It installs the locked package versions and a Python matching your request; set an exact
`python_version` (e.g. `3.14.2`) if the patch version must match too.

- `code/pyapp/generated/uv.lock`
- `code/pyapp/generated/.python-version`
- `code/pyapp/generated/auto_generated_icons.json`

**As a self-contained folder.** Run *make-self-contained* in the developer tools and accept the
settings it shows. Copy the whole folder to the other PC, for example as a zip (a Git clone is not
enough: Git ignores the local uv, Python and packages). Run Setup there once to create the shortcuts.
Nothing is downloaded or installed. The folder now contains Python and third-party packages, so
[their licenses apply too](LICENSE.md).

Before you publish your app, replace the license placeholder in [`LICENSE.md`](LICENSE.md).

## Reference

### Shortcuts

| Shortcut | What it does |
| --- | --- |
| **&lt;name&gt;** | Starts the app with a console window |
| **&lt;name&gt; (No-Terminal)** | Starts it without one, for GUI apps |
| **&lt;name&gt; (Browser)** | Starts it with its console in a browser tab |
| **&lt;name&gt; (Settings)** | Opens `code/settings.py` |
| **&lt;name&gt; (STOP)** | Stops every running instance of this copy |
| **&lt;name&gt; (Logs)** / **(Crash-Logs)** | Opens the matching folder |
| **&lt;name&gt; (Edit-Code)** | Opens `main.py` in VS Code, or Notepad |
| **&lt;name&gt; (Folder)** | Opens `open_folder_path`, e.g. where the app saves captures (off until you set it) |

Rename a shortcut in the settings, or set its name to `""` to remove it. `desktop_shortcuts`, for
example `["no_terminal"]`, adds them to the desktop. Every copy of the project has its own taskbar
group, so two apps made from this template never mix their windows.

### Common settings

All in `developer_settings.py`. Mistakes are reported with the setting's name when you start the app.

| Setting | Controls |
| --- | --- |
| `instance_policy` | Started twice: `"allow"`, `"focus"`, `"prevent"`, `"replace"` or `"ask"` |
| `close_after_success`, `close_after_failure` | Whether the window closes or waits for Enter |
| `open_crash_log_after_failure`, `play_sound_after_failure` | What happens after an error |
| `use_classic_terminal` | Classic console, or Windows Terminal with tabs |
| `terminal_opacity` | Entire native window opacity: `None` keeps the host default, `0.8` means 80%, `1` is opaque |
| `always_on_top` | Keep the native terminal above other windows without taking keyboard focus |
| `hide_minimize_button`, `hide_maximize_button` | Remove classic conhost caption styles; Windows may disable a single button instead of hiding it |
| `confirm_on_close` | `"close"` everywhere; `"block"` for conhost; `"prompt"` / `"hide"` for the browser |
| `allow_minimize`, `allow_maximize` | Permit classic-console minimize/maximize actions; independent of hiding caption buttons |
| `wrap_terminal_output` | Wrap terminal output (default `True`); browser gear menu can change it live. Native `False` can overwrite the rightmost column; browser `False` uses horizontal scrolling up to 1,000 columns. Logs retain full lines. |
| `highlight_on_success`, `highlight_on_failure` | Steady green/red taskbar indicator while the completion window stays open |
| `taskbar_flash_on_success`, `taskbar_flash_on_failure` | Windows taskbar attention flashing until the terminal is activated |
| `have_running_animation_in_taskbar` | Moving indeterminate taskbar progress indicator while the app runs (without a terminal: on the app's own windows) |
| `set_app_window_icon` | The project icon on the app's own windows while they show a GUI framework's default icon (any framework) |
| `app_window_always_on_top` | Keep the app's own windows above other windows, for any GUI framework (`always_on_top` does it for the terminal) |
| `set_app_window_title` | `program_name` as the title of the app's own windows while they show a default title (`tk`, `python`, none) |
| `terminal_title` | Title of the app's terminal (window, Windows Terminal tab, browser tab); default `program_name`, e.g. `f"{program_name} (Terminal)"` to tell it apart from the app's windows |
| `remember_app_window_placement` | The app's first window reopens where, and as large as, it was last closed (per PC; not off-screen; `pyapp_api.reset_window_placement()` forgets it) |
| `notify_when_hidden_in_tray` | The Windows notification that explains the tray icon when a window is hidden into the tray, until it was restored once (`False`: silently; API: `minimize_to_tray(notify=False)`, `close_to_tray(notify=False)`) |
| `close_app_window_to_tray` | The X of the app's first window hides it into the system tray instead of ending the app; Stop still ends it (also `pyapp_api.close_to_tray()`) |
| `restart_after_crash` | Start the app again after a crash, up to this many times in a row (`0`: never) |
| `hide_root_items` | Windows hidden attribute for files and folders directly in the project root. Set a name to `True` to hide it or `False` to show it, then run Setup. For example, `{".github": True, "AGENTS.md": False}`. |
| `taskbar_jump_list` | Entries in the taskbar button's right-click menu, in dictionary order. Example `{"logs": "auto", "SEPARATOR_1": "auto", "terminal": "on"}`. Use `"on"` to show an available action and `"off"` to hide it. Shortcut entries also accept `"auto"` to follow the corresponding shortcut setting, and separators accept `"auto"` to divide visible groups. Give each separator a unique key (`"SEPARATOR_1"`, `"SEPARATOR_2"`, etc.). Setup collapses adjacent separators and removes separators at either end. Windows adds the button's own launch mode below the menu. Run Setup to apply changes. |
| `issue_log_lines` | How many of the app's last printed lines `pyapp_api.report_issue()` can include, kept in memory (also with logs off); `0`: none |
| `app_window_title_bar` | Title bar of the app's windows: `"dark"` (default), `"light"`, `"windows"` (follows Windows' app mode), `""` leaves it |
| `jump_list_labels` | Titles by entry, including each launch mode (`"terminal"`, `"no_terminal"`, `"browser_terminal"`). An empty or omitted title uses the default, which follows the shortcut name without `program_name` where available. |
| `title_after_success`, `title_after_failure`, `title_after_keyboard_interrupt` | Completion titles evaluated as f-strings directly in developer settings |
| `sound_after_success`, `sound_after_failure` | WAV paths used by `play_sound_after_*`; `""` disables, environment variables expand |
| `windows_notification_on_success`, `windows_notification_on_failure` | Windows completion notification switches, including runs that close immediately |
| `windows_notification_title`, `windows_notification_message_on_*` | Use f-strings for the program name; optional runtime fields: `{outcome}`, `{message}`, `{log_path}`, `{crash_log_path}` |
| `browser_terminal_address` | The browser terminal's address (`""`: automatic and stable) |
| `print_prefix`, `input_prefix` | Timestamps or other text before each line |
| `print_postfix`, `input_postfix` | Text at the end of each printed line and after each input prompt; `log_*` variants for the log |
| `log_path`, `crash_log_path` | Log locations; both accept date codes |
| `stop_timeout_seconds` | How long the app gets to close before it is terminated |
| `execution_timeout_seconds` | The longest one run may take before it is stopped and counted as a failure (default `None`: no limit) |
| `working_directory` | Existing absolute or developer-settings-relative working folder; `""` keeps the usual folder selection |
| `keyboard_interrupt_action` | Ctrl+C: `"interrupt"`, `"ignore"` or `"confirm"` (Windows dialog); explicit Stop still works |
| `after_interpreter_crash_script` | Optional noninteractive cleanup script after a recognized hard interpreter crash; separate recovery output log |
| `start_with_windows`, `windows_startup_launch_mode` | Per-user Windows sign-in shortcut; run Setup to apply/remove it. Modes: `"no_terminal"`, `"terminal"`, `"browser"` |
| `main_script_path` | Which file to run, if not `main.py` |
| `packages`, `requirements_path`, `dependency_groups`, `package_indexes` | The packages the app needs, and extra package indexes |

See [runtime settings](code/pyapp/DONT_CHANGE/docs/RUNTIME_SETTINGS.md) for path examples,
Ctrl+C limits, crash-cleanup context and Windows Startup behavior, plus logging/buffering
and startup-performance notes.

Native window options leave browser windows alone. Alpha, always-on-top or taskbar status opens Windows Terminal
in a dedicated window so unrelated tabs are unaffected. WT draws its own caption buttons, so
the hide-button settings apply only to conhost. Unsupported close modes report an error before
launch: external console close notifications cannot cancel closing for a prompt or hide action.
`"block"` disables conhost's Close command; Ctrl+C, the Stop shortcut, program completion and
Task Manager still work. The defaults preserve existing behavior.

The jump list's **Minimize to tray** hides the app's windows into the system tray while it keeps
running: the native terminal together with the app's own windows, behind one tray icon. Its icon is
beside the clock, possibly inside the hidden-icons arrow: click it or its notification to restore the
windows, or right-click for **Restore / Stop program**. Restoring removes the tray icon. Stop affects
only that run and allows opted-in cleanup before the usual `stop_timeout_seconds` close period. A
Windows tray notification explains where the window went, until the window was restored once
(`notify_when_hidden_in_tray`). Windows notification settings / Do not disturb can suppress the
banner. Explorer restart restores the window. The browser terminal is left alone, since hiding the
browser would hide every tab.

Taskbar indicators affect native conhost/WT terminals; they do not modify the shared browser window
or windows created by your GUI code. Activity is cleared at completion (including Ctrl+C); steady
success/failure colour and flashing require the completion window to stay open. Windows controls
the final appearance, flash cadence and grouping. The standard activity indicator conveys running
status, not a measured completion percentage. Caption allow/hide controls apply only to conhost.

Windows notifications use the built-in Windows PowerShell, with no additional Python packages.
Setup registers the app's AppUserModelIDs, also without Start Menu shortcuts; where it has not run on
this PC (a copied or moved folder), the first notification registers its ID itself.
They work for terminal, browser and no-terminal starts and do not require keeping a terminal open.
Windows notification settings, Do not disturb, or policy may suppress banners; the launcher reports
blocked notifications when Windows exposes the reason. Toast audio is silent so `play_sound_after_*`
controls sound. The browser's own notification switches remain independent. Completion titles and
program-name expressions are evaluated once in developer settings; they are not formatted again.
Only the four named runtime notification fields are substituted at exit, in one pass; other braces
and braces inside substituted values remain literal. Text is escaped, never executed as PowerShell.
Clicking a notification opens the crash log, or the log if there is none; its buttons open each.
A new notification replaces the previous one of the same app instead of piling up.

<details>
<summary><b>Where uv, Python and the packages live</b></summary>

| Setting | Options |
| --- | --- |
| `python_source` | `"uv_user"` (per-user folder shared by projects), `"local"` (inside this project, portable) or `"system"` (a Python already on this PC; nothing is downloaded) |
| `uv_prefer` | `"global"` or `"local"`: which uv to use when both exist |
| `uv_install_if_missing` | `"global"` (for your Windows user, added to your user PATH), `"local"` (downloaded into the project and checked against its published SHA-256) or `"never"` |
| `uv_version` | `""` (latest), an exact version such as `"0.11.32"`, or a range such as `">=0.9,<1"` |
| `register_python_globally` | For `"uv_user"`: register the Python with the `py` launcher and put it on PATH |
| `uv_cache` | `"global"` (per-user cache) or `"local"` (inside the project) |
| `use_system_certificates` | Use the Windows certificate store, which some company proxies require |

Settings marked `[bootstrap]` are read before any Python exists, so keep them on one line as plain values.

</details>

### Logs and crash reports

- **Log:** a UTF-8 file per run with your prints and inputs (optionally timestamped), including the
  output of native code and child processes. Lines starting with `----` and the time are notes
  from the launcher: when the run started, and how it ended (normally with its exit code, with an
  error, Ctrl+C, Stop, the window closed with X, or a hard crash) and after how long.
- **`.output.log`:** that raw output next to it, including the last moments before a hard crash;
  written in `code/pyapp/DONT_CHANGE/tmp/runs/<run>` while the app runs, and moved next to the log only when the
  app does not end normally and something was written to it.
- **Crash log:** the error report, written after every failure and Ctrl+C, followed by the app's
  installed packages with their versions and everything the app printed.
- **Variable values:** the values of the variables in the failing functions go into a separate file
  beside the crash log (`crash_log_..._variables.txt`), not into the crash log itself, because they
  can contain passwords or personal data. Larger than 1 MB, they are saved only when chosen in the
  crash window, which shows their size.
- **Sending a crash to you:** the crash window's numbered menu offers to copy the report (on by default,
  `crash_report_copy_button`) and to open a prefilled issue on `github_repository`: by default the
  GitHub repository of the project's git remote, or one you name (`"you/your-app"`, or any `https://` issue
  form). GitHub gets the forms in `.github/ISSUE_TEMPLATE`. `problem_reports` and `feature_requests`
  switch each kind off everywhere it is offered ([what reports need](#reports-and-update-checks)).
  Variable values are never included; paths and the error message are, and the user sees the text
  before sending it.

Logging turns stdout and stderr into pipes. If your app needs a real console, set
`enable_log_for_terminal_start = False`.

### Reports and update checks

The people using your app can report problems, request features and hear about new versions. All
of it goes through one repository, `github_repository`.

**For problem reports and feature requests:**

- **A GitHub repository.** By default it is the git remote `origin` of the project folder. A copy
  without git (e.g. from a zip) has none, so write it in: `github_repository = "you/your-app"`. An app
  that kept the template's remote does not report to PyApp-Template.
- **The issue forms** in `.github/ISSUE_TEMPLATE` (`bug.yml`, `feature.yml`), which the template
  ships. They have the fields that the reports fill in. Without them, GitHub opens a blank issue.
- **A public repository.** The people reporting also need a GitHub account. They see and can edit
  everything before they submit; nothing is sent by itself.
- **Where it is offered:** the crash window, the jump list (`"report_problem"`,
  `"request_feature"`), `code/pyapp/report/` and `pyapp_api.report_issue()`. Set `problem_reports` or
  `feature_requests` to `False` to switch a kind off everywhere it is offered; the `.cmd` files in
  `report/` then say so.

**For update checks** (`check_for_app_updates`, on by default):

- **`app_version`**, e.g. `"1.2.0"`. Without it there is nothing to compare, and the checks stay off
  without a message.
- **A GitHub repository** as above. An `https://` issue form instead of a repository allows no checks.
- **A published GitHub Release, not just a tag.** Its tag (`v1.3.0` or `1.3.0`) must be newer than
  `app_version`. Drafts and pre-releases do not count.
- **A public repository.** GitHub does not answer the check for a private one, and the check stays
  silent.

The app asks GitHub at most once a day, in the background, and shows one Windows notification per
new version; a click opens the release page. The jump list's `"check_for_updates"` asks at once and
shows the answer in a terminal window: the new release's notes, or why it could not check.

**After changing these settings, run Setup again** so the jump list shows the right entries.

### Dev tools

Double-click **`code/pyapp/Open Developer Tools Menu.cmd`** for a numbered menu of every tool, or
give it a command in a terminal, e.g. `"Open Developer Tools Menu.cmd" add requests`.

| Command | Purpose |
| --- | --- |
| `add` / `remove` / `clear-packages` | Add or remove packages and record the change; or remove all |
| `upgrade` | Upgrade all or named packages within their limits |
| `sync` | Sync the project exactly with `uv.lock`, then restore local requirements |
| `list-packages` | What is installed and why; `--outdated` shows newer versions |
| `find-imports` / `reset-imports` | Add the packages your code imports, or reduce the list to them |
| `terminal` | A command prompt with the environment active and uv on PATH |
| `change-python` / `update-python` | Switch the Python version, or update to the newest patch |
| `make-self-contained` | Put uv, Python and packages into this folder for offline use |
| `export` | Write a pinned `requirements.txt` from `uv.lock` |
| `compilation` | Build an `.exe` (or a Linux version); settings in `code/pyapp/compilation` |
| `check-ruff` / `check-pyrefly` / `check-ruff-pyrefly` | Check the app's saved code with selectable levels |
| `run-tests` / `status` / `clean` / `remove-shortcuts` | Tests, state, cleanup and shortcut removal |
| `check-migration` | What an app moved onto the launcher may still need to change (Setup runs it once) |
| `update-launcher` | Update `code/pyapp/DONT_CHANGE` to the newest release, showing the changes first |

The [code/pyapp guide](code/pyapp/README.md#developer-tools) describes every command and typical workflows.

### GitHub Actions

`github_actions` in `developer_settings.py` defaults to `["leaks-main", "checks-main"]`.
Run Setup and commit the generated files in `.github/workflows` along with the app's
`generated/uv.lock` and `generated/.python-version`. Set `github_actions = []` to turn off all
managed workflows.

- `"leaks-main"` runs PyApp's scan for secrets and personal data and a separate Gitleaks credential
  scan on pushes, pull requests and merge queues targeting `main`. Use `"leaks-all"` to cover every
  branch. Download the redacted SARIF report from the workflow's `gitleaks-results` artifact.
  Add reviewed Gitleaks fingerprints to `.github/.gitleaksignore` in the app repository if needed.
- `"checks-main"` runs Ruff lint, Ruff format and Pyrefly in the app's Windows environment, then the
  tests in `code/tests`. It runs on pushes, pull requests and merge queues targeting `main`.
  Use `"checks-all"` to cover every branch. A folder without tests passes, as with `run-tests`.
  The workflow uses the app's committed checker configuration. Pyrefly warnings appear in the
  log and tests still run. Errors and tool failures block the workflow. To skip folders in both
  GitHub Actions and the local app hooks, set `app_check_exclude_folders = ["code/vendor"]` in
  `developer_settings.py`. Use paths relative to the repository root.
- Add `"compile-all"` to opt in to Windows builds for each pushed `v*` tag (or when started
  by hand), with the preset in `code/pyapp/compilation/settings.json`. It signs a build provenance
  attestation, so anyone can check that a download was built from your repository's commit
  (`gh attestation verify <file> --repo you/your-app`), and adds the build to the tag's release.
  Use `"compile-main"` to require tagged commits to be in `main`'s history and limit manual branch
  builds to `main`. [Compilation guide](code/pyapp/compilation/README.md#building-on-github-with-proof-of-origin)

Choose one variant per workflow. The short names `"leaks"`, `"checks"` and `"compile"` still work
as `"leaks-main"`, `"checks-main"` and `"compile-all"`. Both variants of each workflow use the same
filename. All workflows can also be started by hand.

Once the workflow has run successfully on GitHub, add **PyApp app checks** as a required status
check in the branch ruleset or protection rule for `main`. See
[GitHub's required status check rules](https://docs.github.com/en/repositories/configuring-branches-and-merges-in-your-repository/managing-rulesets/available-rules-for-rulesets#require-status-checks-to-pass-before-merging).

Setup updates its generated workflow files and removes them when you take the corresponding name
out of `github_actions`. To customize a generated workflow, rename its file and remove the name
from the setting.

### Git hooks

`git_hooks` in `developer_settings.py` chooses checks that Git runs on your PC. Setup turns them on
when the project folder is a Git repository, by setting `core.hooksPath` to
`code/pyapp/DONT_CHANGE/data/git_hooks` in the repository's own configuration:

| Name | When | What |
| --- | --- | --- |
| `"leaks"` (default) | before each commit | Secrets and personal data in the staged changes. A secret in a commit is the hardest thing to take back once it is pushed. |
| `"ruff"` | before each commit | Ruff lint and format check of the staged app files (`app_check_exclude_folders` applies) |
| `"pyrefly"` | before each commit | Pyrefly checks the app's files with its environment. Warnings are shown and do not block commits. Errors listed in `pyrefly-baseline.json` in the project folder do not block either; make it with `pyrefly check --baseline=pyrefly-baseline.json --update-baseline`. |
| `"tests"` | before each push | The app's tests (`code/tests`, or as the project's pytest configuration says), like the dev tool `run-tests` |

Your own hooks go in `code/git_hooks` (for example a `pre-commit` or `pre-push` shell script); they
run after the chosen checks and are committed with the app, so every clone runs them. A hook in
`.git/hooks` keeps working too. To skip all of them once, use `git commit --no-verify` or
`git push --no-verify`; `git_hooks = []` turns the chosen checks off. Setup leaves the setting alone
when another tool (Husky, for example) already set `core.hooksPath`, and tells you.

### Linux

The launcher is Windows only. On Linux, `code/pyapp/fallback_start/Start without launcher --LINUX.sh` starts the
app directly with a Python you choose at the top of that file; it installs nothing. Shortcuts,
logs, crash reports, the browser terminal, taskbar features and notifications are not available
there, and packages must be installed into that Python yourself. Code that reads the launcher's
variables with `os.environ.get` and a fallback runs unchanged.

To see your app run on Linux without a second PC, use *test-linux* in the developer tools: it
starts the app in WSL, Windows' built-in Linux, where its window appears like a Windows one. It
offers to install WSL and Python with tkinter in Linux first.

### What it changes on your PC

Everything stays in the project folder, except, with the default settings:

- If no uv is found, uv is installed for your Windows user and added to your user PATH.
- Python is installed in uv's per-user folder, registered with the `py` launcher and put on PATH.
- uv keeps a per-user download cache.
- If your uv cannot provide the requested Python, a newer uv is placed in `%LOCALAPPDATA%\PyApp-Template\uv` (not on PATH).
- A Start Menu folder holds the shortcuts.
- With the browser shortcut, the start link `<name>://` is registered for your Windows user (`HKCU\Software\Classes`).
- The app's taskbar identities are registered for your Windows user (`HKCU\Software\Classes\AppUserModelId`),
  with its name and icon, so Windows shows its notifications even without Start Menu shortcuts.
- Explorer keeps the taskbar jump list for each of the app's taskbar identities.

Inside the project folder, Setup also removes Windows' download mark ("Mark of the Web") from the
scripts and programs (`.cmd`, `.bat`, `.ps1`, `.py`, `.exe`, ...), like *Unblock* in a file's
Properties, so Windows does not warn before each of them. Files outside the folder keep theirs.

The dev tool `remove-shortcuts` removes the shortcuts, the start link and the registration again.
To keep uv, Python and its cache inside the project, set `python_source`, `uv_prefer`,
`uv_install_if_missing` and `uv_cache` to `"local"`. To skip the Start Menu folder, set
`start_menu_shortcuts = False`.

### Troubleshooting

Start with *status* in `code/pyapp/Open Developer Tools Menu.cmd`: it shows the current state and any errors the
launcher ignored on purpose.

| Problem | Solution |
| --- | --- |
| Windows warns before running a downloaded `.cmd` | Windows marks files from a browser download, and extracting a zip copies the mark. Choose **More info**, then **Run anyway**, if you trust the source; Setup then removes the mark from the folder's scripts. Or unblock the zip in its **Properties** before extracting. With Smart App Control on, Windows might block them instead (not tested yet); a Git clone carries no mark. |
| Shortcuts stopped working | The folder moved or a path setting changed. Run Setup again. |
| A package or Python change fails | Close all running instances first: Windows locks files in use. |
| Installing fails with long-path errors | Move the project to a shorter path such as `C:\Apps\MyApp`. |
| Downloads fail on a company network | Set `use_system_certificates = True`. |
| `input()` or a console library misbehaves | Set `enable_log_for_terminal_start = False` for a real console. |
| The environment seems broken | Delete `code/pyapp/generated/.venv`; the next start rebuilds it. |

## Project layout

```text
.
├── Setup - run first and after moving folder.cmd
├── AGENTS.md                       instructions for AI coding agents
├── code/
│   ├── main.py                     ◀ your app
│   ├── settings.py                 ◀ optional settings for your users
│   ├── tests/                      ◀ your app's tests (run_all_tests.cmd)
│   ├── pyapp_api.py                makes "import pyapp_api" work without the launcher
│   └── pyapp/
│       ├── developer_settings.py   ◀ app, Python and package settings
│       ├── Open Developer Tools Menu.cmd  every developer tool
│       ├── compilation/            settings for building an .exe (optional)
│       │   └── output/            the builds (ignored by Git)
│       ├── icons/                  icon source images and generated icons
│       ├── fallback_start/         start the app without the launcher (Windows, Linux)
│       ├── generated/              lock file, .venv, local uv and Python (created by the launcher)
│       └── DONT_CHANGE/            the launcher
├── logs/
└── crash logs/
```

How the launcher starts your app, step by step and file by file, is in the
[launcher documentation](code/pyapp/DONT_CHANGE/README.md#overview). Which files your app does not
need: [What you can delete](code/pyapp/README.md#what-you-can-delete).

### Updating the template

Run *update-launcher* in the developer tools: it downloads the newest release, shows the
changelog, new settings and changed files, and replaces `code/pyapp/DONT_CHANGE` after you agree
(the previous version stays in `code/pyapp/generated/backups`). Or replace the folder by
hand. Your code and settings are outside that folder, and new settings use their defaults until you
add them. Major versions may need extra steps, listed in
[`CHANGELOG.md`](code/pyapp/DONT_CHANGE/CHANGELOG.md); the tool asks for `--allow-major` then.

To hear about new versions, set `check_for_launcher_updates = True`. Setup and the developer menu
then show a newer release with both versions, their dates and a link to the changes. GitHub is
asked at most once a day, and nothing is updated by itself; *skip this version* and *don't check
again* are remembered in `code/pyapp/DONT_CHANGE/tmp/update_check.json`.

## License

The launcher (`code/pyapp/DONT_CHANGE`) is MIT-licensed, including the bundled
[xterm.js](https://github.com/xtermjs/xterm.js) files of the browser terminal (MIT, © the xterm.js
authors). uv, Python and third-party packages keep their own licenses. Your project's own license
goes in [`LICENSE.md`](LICENSE.md), which explains which terms cover which files.

Made by [Florian Lindinger](https://github.com/FlorianLindinger/PyApp-Template).
