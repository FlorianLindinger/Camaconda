<div align="center">

<img src="code/pyapp/icons/icon.ico" alt="App icon" width="96">

# PyApp-Template

**Ship a Python script or GUI as a real Windows app: shortcuts, an icon, crash reports and a pinned Python, without compiling anything.**

![Platform: Windows 11](https://img.shields.io/badge/platform-Windows%2011-0078D4)
![Python 3.8+](https://img.shields.io/badge/python-3.8%2B-3776AB)
![Powered by uv](https://img.shields.io/badge/powered%20by-uv-DE5FE9)
![License: MIT](https://img.shields.io/badge/license-MIT-2EA44F)

</div>

You write `main.py` and list your packages. The people using your app get a folder with
double-clickable shortcuts that carry your app's name and icon. On the first start,
[uv](https://docs.astral.sh/uv/) installs the exact Python and package versions you chose, for the
current Windows user and without admin rights. Nobody installs Python, activates an environment or
types a command.

<p align="center">
  <img src="code/pyapp/DONT_CHANGE/data/readme_resources/taskbar-comparison.png" alt="Taskbar comparison. Before: three entries for a batch window, a terminal and an app with a default icon and name. With PyApp-Template: a single entry named My App with its own icon. After a crash: one entry named Failure, with the terminal showing the error." width="620">
</p>

- [Quick start](#quick-start)
- [Why PyApp-Template](#why-pyapp-template)
- [Building your app](#building-your-app)
- [Shipping your app](#shipping-your-app)
- [Reference](#reference): shortcuts, settings, logs, dev tools, what it changes on your PC, troubleshooting
- [Project layout and updates](#project-layout)

## Quick start

**You need:** Windows 11 (x64) and an internet connection for the first setup. Python is not
required. Windows 10 should work too, but is not tested yet.

1. Clone or [download](../../archive/refs/heads/main.zip) this repository.
2. Optional: set `program_name` and `python_version` in `code/pyapp/developer_settings.py`.
3. Run **`Setup - run first and after moving folder.cmd`**.
4. Start the example app with the new shortcut named after `program_name`.
5. Replace `code/main.py` with your own code.

If Windows says "Windows protected your PC" when you start Setup from a downloaded zip, choose
**More info**, then **Run anyway**; Setup then unblocks the folder's other scripts. A Git clone
never gets this warning.

Run Setup again after moving or renaming the folder.

## Why PyApp-Template

| | Run the script<br><sub>`python main.py`, `uv run`</sub> | Freeze it into an `.exe`<br><sub>PyInstaller, Nuitka</sub> | **PyApp-Template** |
| --- | --- | --- | --- |
| **What users do** | Install Python and the packages, use a terminal | Double-click the `.exe` | Run Setup once, then double-click a shortcut |
| **Admin rights** | Often needed on company PCs | Not needed | Never needed |
| **Same packages everywhere** | Only if you manage it | Frozen at build time | Locked in `uv.lock`, installed exactly |
| **After changing the code** | Restart | Rebuild and redistribute | Restart |
| **Changing Python or packages** | By hand, on every PC | Rebuild and redistribute | Change a setting; every PC follows on its next start |
| **Build step** | None | Hidden imports, data files, DLLs | None |
| **Antivirus warnings** | Rare | Common for unsigned builds | Rare: plain Python files and the official interpreter |
| **Name, icon, taskbar** | Python's or the terminal's | Name and icon | Yours on every window; the running app joins its pinned shortcut, console included |
| **Without a console** | Prints and errors are lost | Errors show in a bare dialog, if at all | Prints go to a log; a window opens only when the app fails |
| **When it crashes** | The window may vanish | The window vanishes | A readable report stays open, and a crash log is written |
| **Missing package** | `ModuleNotFoundError` | Rebuild | Offers to install it and restart |
| **Users can read the code** | Yes | No | Yes |

**Choose another tool when** you must hide your source code, need a single file, or target macOS or
Linux: freeze it, or use [Briefcase](https://briefcase.readthedocs.io/). For a command-line tool for
other developers, `uv tool install` or `pipx` is simpler.

### What you get

**While you build it:**

- No build step: your editor, debugger and tools work as usual, and a change needs only a restart.
- Python and packages are settings in `developer_settings.py`; a Python change can be undone.
- Colored tracebacks with source lines, chained exceptions and exception groups; hard interpreter
  crashes and errors in threads are reported too.
- A log of every run, also without a console, and a crash log after every failure.
- `import pyapp_api` for notifications, taskbar progress, dialogs, the system tray, saving on
  shutdown and more, without Windows API code ([all helpers](#the-pyapp_api-helpers)).
- Ready for Git and GitHub: `.gitignore`, license files, a leak check before each commit, and
  optional GitHub Actions.

**For the people using it:**

- Shortcuts in the folder and the Start Menu, and one taskbar entry with your app's name and icon.
  Its right-click menu starts the app other ways, opens the settings and logs, hides the window
  into the system tray, or stops it.
- A *(No-Terminal)* shortcut for GUI apps, and a *(Browser)* shortcut that shows the console in a
  browser tab ([the browser terminal](#the-browser-terminal)).
- Your icon and name on any GUI window that shows a framework default (Tk's feather, `python`), and
  the window reopens where it was closed.
- A *(Settings)* shortcut that opens `code/settings.py`, which your app reads with `import settings`.
- After a crash: the report stays open, can be copied or sent as a prefilled GitHub issue with
  secrets and personal data removed, and *(STOP)* ends every running copy.

## Building your app

You normally edit three files:

| File | Purpose |
| --- | --- |
| `code/main.py` | Your application. The example is a small window with one button per launcher feature. |
| `code/pyapp/developer_settings.py` | Name, Python, packages and behavior, sorted from important to rarely needed; every setting is explained there. |
| `code/settings.py` | Optional settings for the people using your app, read with `import settings`. |

The `code` folder is always on the import path, so `import settings` also works from a script in a
subfolder. Build file paths from `__file__`, not from the working folder.

### Packages

List them in `developer_settings.py`; the next start installs them:

```python
packages = """
requests
numpy>=2
"""
```

The block accepts what a `requirements.txt` accepts. You can also use *add* and *find-imports* in
`code/pyapp/Open Developer Tools Menu.cmd`, or just start the app: a missing import offers to add
the package and restart. A package removed from the block stays installed until you run *sync*.

**Existing code** with a `requirements.txt`, `pyproject.toml`, `Pipfile` or similar: put it into
`code`, and Setup offers to take over its packages, with the exact versions of a lock file next
to it. From a `pyproject.toml` it also offers package indexes, git sources, `requires-python`, the
name and the version.

### Python version

```python
python_version = "3.14"     # newest 3.14.x
python_version = "3.14.6"   # exactly this version
python_version = "3.14t"    # free-threaded build
python_version = ""         # newest stable, chosen once and then kept
```

Ranges such as `"3.12-3.14"` work too. Changing the version later shows a menu to keep or upgrade
your packages, or undo the change. PyPy works as well (`"pypy@3.11"`): *change-python* first lists
the packages that have no PyPy build.

### Icons

Replace `code/pyapp/icons/icon.png`, run `regenerate icons.cmd`, then Setup. Every icon size and
status icon is made from that one image, sharpened for the small sizes.

### The pyapp_api helpers

`import pyapp_api`. Every function also runs with plain `python main.py`, where launcher features do
nothing and return a neutral value. Each docstring in
[`app_api.py`](code/pyapp/DONT_CHANGE/app_api.py) has the details.

| Function | What it does |
| --- | --- |
| **App lifecycle** | |
| `launched()`, `instance_count()` | Whether the launcher started the app; how many copies run |
| `on_new_start(callback)` | Receive the arguments of later starts, e.g. a file to open |
| `on_stop(callback)` | Save when the app is stopped, or Windows signs out or shuts down |
| `on_settings_changed(callback)` | React when the user saves `code/settings.py` |
| `restart()`, `keep_awake()` | Start the app again; keep the PC awake in a `with` block |
| `add_packages(...)`, `remove_packages(...)` | Change packages while the app runs |
| **Windows and the taskbar** | |
| `bring_to_front()`, `flash()` | Bring the window forward; flash its taskbar button |
| `set_title(text)`, `set_progress(fraction)`, `set_overlay(icon)`, `highlight(color)` | Title, progress, badge and color on the taskbar |
| `minimize_to_tray()`, `close_to_tray()` | Hide the window in the system tray |
| `confirm_close(question)`, `on_close(callback)` | Ask or decide before the window closes |
| `reset_window_placement()` | Forget the remembered window position |
| **Notifications and dialogs** | |
| `notify(title, message)` | A Windows notification with the app's name and icon |
| `message_box(text)`, `ask_yes_no(question)` | Simple dialogs |
| **Logs, reports and updates** | |
| `report_error(error)`, `open_log()`, `open_crash_logs()` | Crash report for a caught error; open the logs |
| `report_issue(kind)` | Open a prefilled bug report or feature request |
| `check_for_update(repository, version)` | The newer GitHub release of your app, or `None` |

```python
import pyapp_api

pyapp_api.on_stop(save_everything)
with pyapp_api.keep_awake():
    for done in range(100):
        pyapp_api.set_progress(done / 100)
pyapp_api.notify("Export finished", "12 files written")
```

The launcher also passes values such as `PROGRAM_NAME`, `APP_VERSION`, `ICON_PATH` and `LOG_PATH`
as environment variables; read them with a fallback, e.g. `os.environ.get("PROGRAM_NAME", "My App")`.
[The full list](code/pyapp/DONT_CHANGE/README.md#what-the-app-gets).

### Tests, checks and coding agents

- Put `test_*.py` files in `code/tests`; *run-tests* runs them with pytest or unittest.
- *check-ruff-pyrefly* lints, format-checks and type-checks your code.
- `git_hooks` runs the leak check before each commit (default), and optionally Ruff before each
  commit and the tests before each push ([details](#git-hooks-and-github-actions)).
- [`AGENTS.md`](AGENTS.md) tells AI coding agents which files to edit and how to add packages and
  run tests with the launcher's tools. Extend it with your app's conventions.

### The browser terminal

The *(Browser)* shortcut shows your app's console in a browser tab, with a real Windows console
underneath, so `input()`, Ctrl+C and colors behave as usual. It adds search, saving the output,
clickable file paths that open in your editor, notifications when the program ends, and buttons
for the logs and settings. It listens on `127.0.0.1` only, behind a secret key.

<p align="center">
  <img src="code/pyapp/DONT_CHANGE/data/readme_resources/browser-terminal.png" alt="The browser terminal: timestamped output of a data-fitting program with colored OK and warning lines, a finished progress bar and an input prompt. The search bar is open with the term fit, and its five matches are highlighted." width="760">
</p>

It is a self-contained folder that also works without the template:
`python browser_terminal -- python my_tool.py`. See
[its README](code/pyapp/DONT_CHANGE/browser_terminal/README.md).

## Shipping your app

**With Git or a download.** Commit `code/pyapp/generated/uv.lock`, `.python-version` and
`auto_generated_icons.json` with your code. The recipient runs Setup; it installs the locked
versions.

**As a self-contained folder.** Run *make-self-contained*, then copy the whole folder, for example
as a zip. Nothing is downloaded on the other PC. The folder then contains Python and the packages,
so [their licenses apply too](LICENSE.md).

**As an `.exe`.** *compilation* builds one with Nuitka or PyInstaller, if you need it. With
`"compile-all"` in `github_actions`, GitHub builds it for every release tag and signs where it came
from, so anyone can verify that the file was built from your code. See
[the compilation guide](code/pyapp/compilation/README.md).

**Versions and updates.** `app_version` is shown on the splash screen and below the banner.
`git pull` or copied files reach users on the next start. With `check_for_app_updates` (on by
default), users get one Windows notification per newer release on `github_repository`.

Before you publish, replace the license placeholder in [`LICENSE.md`](LICENSE.md).

## Reference

### Shortcuts

| Shortcut | What it does |
| --- | --- |
| **&lt;name&gt;** | Starts the app with a console window |
| **&lt;name&gt; (No-Terminal)** | Starts it without one, for GUI apps |
| **&lt;name&gt; (Browser)** | Starts it with its console in a browser tab |
| **&lt;name&gt; (Settings)** | Opens `code/settings.py` |
| **&lt;name&gt; (STOP)** | Stops every running copy |
| **&lt;name&gt; (Logs)** / **(Crash-Logs)** | Opens the matching folder |
| **&lt;name&gt; (Edit-Code)** | Opens `main.py` in VS Code, or Notepad |

Rename a shortcut in the settings, or set its name to `""` to remove it.

### Settings you will most likely change

All are in `developer_settings.py`, with the rest of them; a mistake is reported with the setting's
name when the app starts.

| Setting | Controls |
| --- | --- |
| `program_name`, `app_version`, `main_script_path` | The app's name and version; which file runs |
| `python_version`, `packages` | Python and packages |
| `instance_policy` | Started twice: allow, focus, prevent, replace or ask |
| `close_after_success`, `close_after_failure` | Whether the window closes or waits for Enter |
| `open_crash_log_after_failure` | Open the crash log after an error |
| `use_classic_terminal` | Classic console, or Windows Terminal |
| `restart_after_crash`, `execution_timeout_seconds` | Start again after a crash; stop a run that takes too long |
| `start_with_windows` | Start at Windows sign-in |
| `log_path`, `crash_log_path`, `print_prefix` | Where logs go; timestamps before each line |
| `taskbar_jump_list` | Entries in the taskbar button's right-click menu |
| `replace_minimize_with_minimize_to_system_tray`, `close_app_window_to_tray` | Hide into the tray instead of the taskbar |
| `git_hooks`, `github_actions` | Checks before commits and pushes; GitHub workflows |

[Runtime settings](code/pyapp/DONT_CHANGE/docs/RUNTIME_SETTINGS.md) explains the working folder,
Ctrl+C, the tray, taskbar indicators, notifications and Windows Startup in detail.

### Logs and crash reports

- **Log:** one file per run with everything the app printed and the input it got, also without a
  console, plus the launcher's notes on how the run started and ended.
- **Crash log:** the error report after every failure and Ctrl+C, with the installed packages and
  everything the app printed.
- **Sending a crash:** the crash window offers *c* to copy the report and *i* to open a prefilled
  issue on GitHub. Variable values are never included, and the user sees the text before sending.

If your app needs a real console instead of logged output, set `enable_log_for_terminal_start = False`.

### Dev tools

Double-click **`code/pyapp/Open Developer Tools Menu.cmd`** for a menu of every tool, or pass a
command, e.g. `"Open Developer Tools Menu.cmd" add requests`.

| Command | Purpose |
| --- | --- |
| `add` / `remove` / `upgrade` / `sync` / `list-packages` | Manage packages; `sync` makes the environment match `uv.lock` |
| `find-imports` | Add the packages your code imports |
| `change-python` / `update-python` | Switch Python, or update to the newest patch |
| `run-tests` / `check-ruff-pyrefly` | The app's tests; lint and type checks |
| `make-self-contained` / `compilation` / `export` | Offline folder, `.exe`, `requirements.txt` |
| `terminal` / `status` / `clean` | A prompt with the environment active; the current state; cleanup |
| `update-launcher` | Update the launcher, showing the changes first |

The [developer guide](code/pyapp/README.md#developer-tools) describes every command.

### Git hooks and GitHub Actions

`git_hooks` chooses checks that Git runs on your PC; Setup turns them on in the project's Git
repository:

| Name | When | What |
| --- | --- | --- |
| `"leaks"` (default) | before each commit | Secrets and personal data in the staged changes |
| `"ruff"` | before each commit | Ruff lint and format check of the staged app files |
| `"tests"` | before each push | The app's tests in `code/tests` |

Your own hooks go in `code/git_hooks` and run after these. To skip the hooks once, use
`--no-verify`.

`github_actions` adds workflows. Choose `"leaks-main"` or `"leaks-all"` for secrets and personal
data, `"checks-main"` or `"checks-all"` for Ruff, Pyrefly and tests, and `"compile-main"` or
`"compile-all"` for tagged Windows builds with a signed proof of origin. Setup keeps their files up
to date. To customize one, rename it and take it off the list.

### What it changes on your PC

Everything stays in the project folder, except, with the default settings:

- uv is installed for your Windows user if none is found, and Python in uv's per-user folder.
- A Start Menu folder holds the shortcuts.
- The app's taskbar identity and, with the browser shortcut, its start link are registered for your
  Windows user, so notifications and bookmarks work.

`remove-shortcuts` undoes the shortcuts and registrations. To keep uv, Python and its cache inside
the project, set `python_source`, `uv_prefer`, `uv_install_if_missing` and `uv_cache` to `"local"`.

### Troubleshooting

Start with *status* in the developer tools: it shows the current state and errors the launcher
ignored on purpose.

| Problem | Solution |
| --- | --- |
| Windows warns before a downloaded `.cmd` | Choose **More info**, then **Run anyway**, or unblock the zip in its **Properties** before extracting. |
| Shortcuts stopped working | The folder moved. Run Setup again. |
| A package or Python change fails | Close all running copies first: Windows locks files in use. |
| Long-path errors | Move the project to a shorter path, such as `C:\Apps\MyApp`. |
| Downloads fail on a company network | Set `use_system_certificates = True`. |
| `input()` or a console library misbehaves | Set `enable_log_for_terminal_start = False`. |
| The environment seems broken | Delete `code/pyapp/generated/.venv`; the next start rebuilds it. |

### Linux

The launcher is Windows only. `code/pyapp/fallback_start/Start without launcher --LINUX.sh` starts
the app directly with a Python you choose, and *test-linux* runs it in WSL. See
[fallback_start](code/pyapp/fallback_start/README.md).

## Project layout

```text
.
├── Setup - run first and after moving folder.cmd
├── AGENTS.md                       instructions for AI coding agents
├── code/
│   ├── main.py                     ◀ your app
│   ├── settings.py                 ◀ optional settings for your users
│   ├── tests/                      ◀ your app's tests
│   └── pyapp/
│       ├── developer_settings.py   ◀ app, Python and package settings
│       ├── Open Developer Tools Menu.cmd
│       ├── icons/                  icon source image and generated icons
│       ├── compilation/            optional .exe builds
│       ├── generated/              lock file and environment (written by the launcher)
│       └── DONT_CHANGE/            the launcher
├── logs/
└── crash logs/
```

How the launcher works is in the [launcher documentation](code/pyapp/DONT_CHANGE/README.md#overview);
which files your app does not need is in
[What you can delete](code/pyapp/README.md#what-you-can-delete).

**Updating the template:** run *update-launcher*. It shows the changelog, new settings and changed
files, and replaces `code/pyapp/DONT_CHANGE` after you agree, keeping a backup. Your code and
settings are outside that folder. Set `check_for_launcher_updates = True` to hear about new versions.

## License

The launcher (`code/pyapp/DONT_CHANGE`) is MIT-licensed, including the bundled
[xterm.js](https://github.com/xtermjs/xterm.js) files (MIT, © the xterm.js authors). uv, Python and
third-party packages keep their own licenses. Your project's license goes in
[`LICENSE.md`](LICENSE.md).

Made by [Florian Lindinger](https://github.com/FlorianLindinger/PyApp-Template).
