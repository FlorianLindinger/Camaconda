# Standalone modules

Each file here works without the rest of this template. Copy it, together with any files of this
folder it names as needed, into another project and import or run it there.

- **Standard library only.** No packages to install and no imports from the launcher.
- **Files may use each other**, but only by relative import (`from . import com_tools`), and the
  docstring names every file needed next to it ("Needs com_tools.py next to it."). Copy them into
  one package folder (a folder you import from, e.g. `mytools/`) so the relative imports work.
- **A file that also runs as a script** (like `splash.py`) imports no other files from here, since
  relative imports do not work in a file started directly.
- **Python 3.8 or newer.**
- **Settings and paths are arguments or module constants**, never read from the template. The
  launcher passes them in from the module that uses the file (for example `scripts/desktop/splash.py`
  for `splash.py`).

`pyapp_tools/tests/src/test_files.py` (`StandaloneTests`) enforces these rules and checks that every file's
docstring contains "Standalone:". A file that needs a launcher import does not belong here.

The last column says which files must be copied along. Sorted by topic: Windows integration first, then files and processes, then everything else.

| File | What it does | Platform | Needs |
| --- | --- | --- | --- |
| `com_tools.py` | Minimal COM helpers with `ctypes`, no pywin32: GUID and property-store structures, error checks, COM setup per thread, and the AppUserModelID that groups a pinned shortcut with its window in the taskbar. | Windows | |
| `shortcut_files.py` | `create_shortcut(path, target, arguments, icon_path=..., working_dir=..., show_minimized=..., app_id=...)` writes a `.lnk`, replacing an existing one only with a complete new file. | Windows | `com_tools.py` |
| `jump_list.py` | `set_tasks(app_id, tasks)` replaces the tasks in the right-click menu (jump list) of every taskbar button and pinned shortcut with that AppUserModelID; an empty list removes them. Explorer keeps the list, so write it once, not on every start. | Windows | `com_tools.py` |
| `app_jump_list.py` | `start(entries)` writes the calling program's own jump list in the background a few seconds after its start: its folder, files, web addresses, requests to the running program, a new start and separators. Never raises. For a program without an installer, e.g. a compiled one. | Windows | `jump_list.py`, `com_tools.py` |
| `app_logs.py` | `start(name, folder)` gives a program without a console a log file, crash logs and a crash message, also for a crash of the interpreter (reported at the next start). With `variables=...` it saves the values of variables beside a crash log. `data_folder(name)` finds its folder in Documents. For a program without a launcher, e.g. a compiled one. | Windows | `text_dialog.py`, and `leak_patterns.py` for a `report_url` |
| `app_update_hint.py` | `start(name, version, repository, state_file)` asks GitHub at most once a day for a newer release and offers its page once per version, or with `install=...` also to install it. `version_key(text)` makes versions sortable. | Windows; `version_key` any | |
| `app_splash.py` | `start()` closes the start picture of a single-file PyInstaller or Nuitka program when its first window shows, at the latest after 30 seconds. | Windows | |
| `app_icon.py` | `start()` gives the windows of a compiled program the icon of its `.exe` instead of the GUI toolkit's. A window with an icon of its own keeps it. | Windows | |
| `app_uninstall.py` | `uninstall(name, places, folders, single_file)` asks with a list of what goes, then a copy of the program's `.exe` waits until it is closed and moves everything to the Recycle Bin; `finish(name)` is that copy's part. | Windows | `text_dialog.py` |
| `text_dialog.py` | `show(title, text, buttons)`: a question or message whose text can be selected and copied, without a GUI toolkit. | Windows | |
| `app_packages.py` | `install(names)` lets a program without a Python install packages into its own folder and import them at once; `start(folder)` makes them importable again after each start, `delete()` removes all. Downloads uv and a matching Python into a temporary folder for that. | Windows | |
| `taskbar.py` | `set_progress(hwnd, state)` (running animation, full green or red bar, clear) and `flash(hwnd)` for any window. | Windows | `com_tools.py` |
| `system_tray.py` | `MinimizeToTray`: a window goes to the notification area when minimized, with a notification (until it was restored once), Restore/Stop menu and recovery after an Explorer restart. Works for windows of other processes too (e.g. a console). | Windows | `com_tools.py` |
| `splash.py` | A startup splash window, run as its own process: a dark card with the icon, the name in a color gradient, one message of up to three lines, an optional version, a loading bar and a turning neon glow with smooth, truly transparent edges. Also saves it as a PNG for programs that can only show a picture while they start. | Windows for the glow; elsewhere the card alone | |
| `image_tools.py` | Builds multi-size `.ico` files from a PNG, with an optional overlay in a corner, and gives a PNG a stable ID from its decoded pixels. Uses Windows' own WPF through PowerShell, so no Pillow is needed. Small sizes are averaged in linear light and sharpened a little. | Windows | |
| `clipboard.py` | `copy_to_clipboard(text)` puts text on the Windows clipboard; returns whether it worked. | Windows | |
| `power.py` | `set_awake(prevent_sleep, keep_display_awake)` keeps Windows from going to sleep or turning off the display while something runs. The request belongs to the calling thread and ends with it. | Windows (does nothing elsewhere) | |
| `processes.py` | Process identities that survive PID reuse, a process and all its descendants, job objects (put this process into a named job, then end everything it started with one call), tree termination without a job, and Windows crash exit codes. | Windows | |
| `file_tools.py` | `FileLock` (one process at a time; Windows releases it after a crash), `atomic_json` (readers never see a half-written file), `remove_tree_inside` (deletes only inside a given folder, careful with junctions), `sanitize_filename`, path helpers. | Any; `FileLock` Windows | |
| `launcher_swap.py` | Swaps a folder for a prepared new version once a given process has ended, keeps the old one as a backup and puts everything back if a rename fails. Run as its own process from outside the folder it replaces. | Any; waiting for the process Windows | |
| `find_imports.py` | Which PyPI packages does a folder of code import? Scans with `ast` (no code runs), drops the standard library and local modules, marks imports in `try/except ImportError` as optional, and maps names to distributions from installed metadata, an optional mapping, or a guess. | Any | |
| `python_request.py` | Understands Python version requests that allow several versions (`"3"`, `">=3.12"`, `"3.12-3.14"`). It turns ranges into specifiers uv accepts and works out which version to record and whether a recorded version still matches. | Any | |
| `leak_patterns.py` | What counts as a secret or personal data in text: `clean_text(text, private)` removes them, `mask(value)` shortens one for display. Shared by the leak check and issue reports, so both recognize the same things. | Any | |

## Examples

```python
from image_tools import generate_ico_from_png

generate_ico_from_png("app.ico", "app.png")  # 256 down to 16 px
generate_ico_from_png("stop.ico", "app.png", "stop_overlay.png")  # overlay at the bottom right
```

```python
from power import set_awake

set_awake(prevent_sleep=True, keep_display_awake=False)
try:
    long_job()
finally:
    set_awake(False, False)  # from the same thread
```

```python
from file_tools import FileLock, atomic_json

with FileLock("state/.lock"):  # waits up to 120 s for another process
    atomic_json("state/status.json", {"step": 3})
```

```python
from find_imports import find_requirements, read_mapping

requirements, unreadable = find_requirements("src", site_packages=".venv/Lib/site-packages")
for requirement in requirements:
    print(requirement.distribution, requirement.imports, "optional" if requirement.optional else "")
```

```python
from python_request import range_specifier, request_matches

range_specifier("3.12-3.14")  # ">=3.12,<3.15"
request_matches(">=3.12", "3.13")  # True
```

The splash closes when its standard input closes, so the app decides when it goes away:

```python
import subprocess, sys

splash = subprocess.Popen(
    [sys.executable, "splash.py", "My App", "icon.png", "Loading ...", "0.5", "1.2.0"],
    stdin=subprocess.PIPE,
)
...  # slow start-up work
splash.stdin.close()  # the splash stays at least 0.5 s, then closes
```

The arguments are the name, the icon, the message, the minimum seconds and, optionally, a version
shown at the bottom right (`""` or left out: none).

To try it on its own: `python splash.py "My App" icon.png "Loading ..." 5 "" preview` (closes after
5 seconds, on a click or on Escape). The icon must be a PNG or GIF; `""` shows a placeholder symbol.
