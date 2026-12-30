# fallback_start

Starts the app's main script directly, without the launcher. Use these when the launcher itself
is broken, or on Linux, where the launcher does not run.

| File | What it does |
| --- | --- |
| `Start without launcher.cmd` | Windows. Double-click it, or run it with arguments, which go to the main script. |
| `Start without launcher --LINUX.sh` | Linux: `sh "Start without launcher --LINUX.sh"`. Arguments go to the main script. |

Both first show the main script, the Python they use, your packages (installed or missing) and
their folders, then run the app. The code that does this is
`../DONT_CHANGE/scripts/actions/start_without_launcher.py`. It needs nothing else from the
launcher, so it keeps working when the rest of `DONT_CHANGE` is broken.

`import settings` works as with the launcher: it reads the user's `settings.py`, which is created from
`../default_settings.py` if missing. In installed mode the launcher's code finds that file. If that code is broken, a
warning says so and the import fails.

## Which Python

**Windows**, the first that works:

1. the app's environment, `../generated/.venv`, if its `python.exe` still starts;
2. the default Python of the `py` launcher;
3. `python` on PATH.

**Linux:** `python_command` at the top of the `.sh` file (Python 3.8 or newer):

```sh
python_command=""                           # first working python3/python on PATH
python_command="python3.12"                 # an installed version on PATH
python_command="/usr/bin/python3"           # an explicit executable
python_command="/home/me/my env/bin/python" # an existing environment, if you want one
```

Use one executable without arguments; a relative path containing `/` starts at this folder. An
invalid explicit choice is reported as an error instead of falling back to another Python. The
script does not look at or create `../generated/.venv`.

Neither script installs anything: not Python, not your packages. If a package is missing in the
chosen Python, the app fails on its first import of it.

## How the app is started

Both read the main file, its arguments, environment variables and the package list from
`../developer_settings.py` as plain values, without running the file. The app runs from
`working_directory` when it is a folder (absolute, or relative to `developer_settings.py`), otherwise
from the main script's folder. The `code` folder is on the import path after the main script's
folder, as with the launcher. Windows backslashes in relative paths in the settings also work on
Linux. Arguments after the script's name go unchanged to the app. On Linux you can also run the
`.sh` file by its full path from any folder.

The app itself must support Linux; the Windows `.ico` is not passed to it there.

## What you don't get

No setup, no package installation, no log, no crash log, no Stop shortcut, no taskbar icon or
name, and `pyapp_api` features do nothing (`pyapp_api.launched()` is `False`). On Windows, run
Setup (`Setup - run first and after folder move.cmd` in the project folder) to repair the
launcher and get these back.

Keep `.cmd` files with CRLF and the `.sh` file with LF line endings (`.gitattributes` keeps
them that way in Git).
