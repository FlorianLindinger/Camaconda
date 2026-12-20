# AGENTS.md

## This app

<!-- What an AI agent should know about this app that the rest of this file does not say: what it
does, where its main parts are, its own rules and pitfalls, how long its tests take. Delete this
comment when you fill it in. The section below comes from PyApp-Template: keep it unchanged, so it
can be replaced with a newer copy from the template. -->

## PyApp-Template

Guidance for AI coding agents working in a project made from PyApp-Template. The template turns a
Python script or GUI into a Windows app: Setup creates shortcuts, and a launcher installs uv, the
pinned Python and the locked packages, runs the app and writes logs and crash reports.
[README.md](README.md) explains it for people.

### Where to edit

| Path | What it is |
| --- | --- |
| `code/main.py` and other modules in `code/` | The app. `main_script_path` in `developer_settings.py` names the main file. |
| `code/settings.py` | Optional settings for the people using the app, read with `import settings`. Not for the app's own configuration. |
| `code/pyapp/developer_settings.py` | The app's name, Python version, packages and behavior. Each setting is documented in the file. |
| `code/pyproject.toml` | Ruff, Pyrefly and pytest settings only; name, version and packages are in `developer_settings.py`. |
| `code/tests/` | The app's tests (`test_*.py`, pytest or unittest). |
| `code/pyapp/icons/icon.png` | The source image for every icon. |
| `code/pyapp/compilation/` | Optional builds: `modifiable_presets.json` (build settings and your presets) and `presets.json` (standard presets). |

Do not edit these:

- `code/pyapp/DONT_CHANGE/` is the launcher. Updates replace the whole folder, so any change is
  lost. If the launcher seems to be the problem, report it instead of patching it
  (`code/pyapp/report/Report PyApp-Template problem.cmd`). Only in the PyApp-Template repository
  itself is the launcher edited: then follow `code/pyapp/DONT_CHANGE/AGENTS.md`.
- `code/pyapp/generated/` is written by the launcher. Its `pyproject.toml` is regenerated from
  `developer_settings.py`, and `uv.lock` changes only through the package tools below.

### Commands

Run these from the repository root in `cmd` or PowerShell. Set `PYAPP_ENTRYPOINT_NO_PAUSE=1` first,
otherwise each command waits for Enter at the end. A tool that asks a question treats closed
input as "cancel", so pass the arguments it needs.

| Task | Command |
| --- | --- |
| Add packages | `code\pyapp\DONT_CHANGE\B\run.bat dev add requests "numpy>=2"` |
| Remove packages | `code\pyapp\DONT_CHANGE\B\run.bat dev remove requests` |
| Show packages and anything that differs from `uv.lock` | `code\pyapp\DONT_CHANGE\B\run.bat dev list-packages` |
| Make the environment match `uv.lock` | `code\pyapp\DONT_CHANGE\B\run.bat dev sync` |
| Run the app's tests (arguments go to pytest/unittest) | `code\pyapp\DONT_CHANGE\B\run.bat dev run-tests -v` |
| Lint, format check and type-check the app (Ruff, Pyrefly) | `code\pyapp\DONT_CHANGE\B\run.bat dev check-ruff-pyrefly` |
| Run the app once, without the launcher | `code\pyapp\generated\.venv\Scripts\python.exe code\main.py` |
| Show uv, Python, environment, shortcuts and errors the launcher ignored | `code\pyapp\DONT_CHANGE\B\run.bat dev status` |
| Regenerate the icons from `icon.png` | `code\pyapp\DONT_CHANGE\B\run.bat icons` |
| Recreate the shortcuts (after moving the folder or changing shortcut settings or icons) | `code\pyapp\DONT_CHANGE\B\run.bat setup` |

`code\pyapp\Open Developer Tools Menu.cmd` lists every tool and runs one when given its name;
[code/pyapp/README.md](code/pyapp/README.md#developer-tools) describes them. The app's Python is
`code\pyapp\generated\.venv\Scripts\python.exe`. If it is missing, run `setup` first.

### Checking your work

- Match the checks to the change. While working, run only the tests for the changed part, and
  `check-ruff-pyrefly` once at the end. Small changes (text, layout, defaults) need no more.
- Run all tests once, when the whole task is done, and only if it changed shared code,
  calculations or saved data. Skip them if a Git hook runs them anyway. After a failure, rerun
  only the failed tests.
- For a quick check, run `code\pyapp\DONT_CHANGE\B\run.bat dev run-tests --suite smoke`.
  Use `test_smoke_...` or `@pytest.mark.smoke` for fast, unattended checks.
  `standard` includes smoke and unmarked tests. `all` adds slow tests. Use `--suite manual`
  explicitly for interactive tests. Plain discovery with empty `test_runs` can run manual
  tests too. Preview rules and working-file counts with `dev test-preview`.
  App test hooks use staged files on commit and each submitted commit on push.
  See [test selection](code/pyapp/README.md#test-selection) for triggers and naming.
- Add or extend a test in `code/tests/` for a fixed bug.
- A GUI app started directly keeps running until its window is closed, so do not start it from a
  command that must return. Test the logic in `code/tests/` instead.
- When the app failed: read the newest file in `crash logs/` (the full traceback, with the
  app's last output) and in `logs/` (everything it printed, also without a console) before
  guessing. Beside a crash log, `<its name>_variables.txt` has the variable values of the failing
  functions when captured (auto-saved up to 1 MB, larger files on request). Both folders are next to this file unless `log_path` /
  `crash_log_path` say otherwise.
  Launcher-side problems that were ignored on purpose are in `code\pyapp\DONT_CHANGE\tmp\diagnostics.log`.

### Rules

- **Packages:** they go in the `packages` block of `developer_settings.py`, either through
  `dev add` / `dev remove` or by editing the block. Never `pip install` or `uv pip install`
  into the environment: such a package is not recorded, and the next exact sync removes it.
- **Only when asked:** `dev change-python` (and `python_version`), `dev make-self-contained`,
  `dev update-launcher`, `dev remove-shortcuts`, `dev release-app` and `compile-app`. They replace
  folders, the environment or the shortcuts or commit and tag, and some ask questions.
- **Launcher helpers:** prefer `import pyapp_api` over writing your own Windows code: `notify`,
  `on_stop` (save on Stop, close, sign-out or shutdown), `set_progress`, dialogs (`message_box`,
  `ask_yes_no`), `keep_awake`, `minimize_to_tray` / `close_to_tray`, `confirm_close` / `on_close`,
  `reset_window_placement`, `instance_count` / `on_new_start`, `report_error`, `report_issue`,
  `open_log`, `restart`, `check_for_update`, `add_packages` / `remove_packages` and more. Every
  function is safe without the launcher. See [the README's list](code/pyapp/DONT_CHANGE/data/project_files/README.md#the-pyapp_api-helpers).
  `notify` and the package functions take a while; call them from a background thread in a GUI.
- **Values from the launcher:** read them with a fallback, e.g.
  `os.environ.get("PROGRAM_NAME", "My App")` or `os.environ.get("ICON_PATH")`, so the app also
  runs with plain `python main.py`. The README section "Talking to the launcher" lists every variable.
- **Imports and paths:** the `code` folder is always on the import path. Don't assume a
  particular working folder; build paths from `__file__` instead.
- **Output:** use `print` (or logging to stdout/stderr); the launcher writes it to the log. Do not
  write your own log files next to the launcher's, and do not catch and hide exceptions just to
  avoid the crash report.
- **Compiled builds:** missing data files or dynamically imported packages go into
  `all-windows-builds` in `code/pyapp/compilation/modifiable_presets.json` (`include_data_files`, `include_packages`, ...), not
  into code workarounds.
- **Platform:** the launcher is Windows only. Keep `.cmd` and `.bat` files with CRLF line endings.
- **Git hooks:** `git_hooks` in `developer_settings.py` runs checks before commits and pushes (the
  leak check by default). Fix what they report; do not use `--no-verify` unless asked.
- **Release notes:** follow `code/pyapp/DONT_CHANGE/docs/RELEASE_NOTES.md` ("Release of an app"). Collect
  changes users will notice under `## unreleased` at the top of `CHANGELOG.md`.
- **Git:** commit `code/pyapp/generated/uv.lock`, `.python-version` and
  `auto_generated_icons.json` together with the change that produced them. Never commit
  `generated/.venv`, `generated/browser_terminal_key.txt`, `logs/`, `crash logs/` or `code/pyapp/compilation/output/`.
