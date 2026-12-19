# AGENTS.md: working on the launcher

**In an app made from PyApp-Template** (`program_name` in `code/pyapp/developer_settings.py` is
not `"PyApp-Template"`), do not edit this folder: updates replace it. Follow the root
[AGENTS.md](../../../AGENTS.md), and report launcher problems with
`code/pyapp/report/Report PyApp-Template problem.cmd` instead.

The rest is for developing PyApp-Template itself.

## Orientation

- [README.md](README.md) is the map: "What happens when you start the app" for the flow from the
  shortcut to the completion window, "Every file" for what each file does.
- To run a launcher script or test directly, use the Python in `tmp\runtime.cmd` (`PYAPP_PYTHON`),
  e.g. `<python> -B -X utf8 pyapp_tools\tests\src\run_regressions.py -q -j 0 test_settings.py`.
  The file exists after the first Setup or start.

## Commands

Run them from the repository root. Set `PYAPP_ENTRYPOINT_NO_PAUSE=1` first (PowerShell:
`$env:PYAPP_ENTRYPOINT_NO_PAUSE='1'`). The `pyapp_tools` batches end with "Press Enter to run
again"; closed input ends them.

| Task | Command (in `code\pyapp\DONT_CHANGE\pyapp_tools\`) |
| --- | --- |
| Launcher tests: all, or groups and files | `tests\run_all.bat [test_shortcuts.py ...]` (all: about 75 s) |
| Ruff lint and format, strict Pyrefly (Python 3.8 target) | `checks\single\verify_launcher.bat [--fix]` |
| Static checks and all regular tests (development pushes default to smoke) | `checks\check_quick.bat` |
| Sync `data/project_files` with the files outside `DONT_CHANGE` | `maintain\update_project_files.bat [--check]` |
| Regenerate the icons | `..\B\run.bat icons` |

## Rules

- Python 3.8 and the standard library only: the launcher runs before any package is installed, and
  `scripts/app_api_support.py` runs in the app's own Python.
- `.bat` and `.cmd` files use CRLF. Other files differ: check a file's line endings before editing
  it. Git Bash's `sed -i` and Python's `read_text()`/`write_text()` turn CRLF into LF without
  notice; edit with bytes (`read_bytes()`/`write_bytes()`) or an editor that keeps them.
  The files `hide_root_items` hides (`AGENTS.md`, `.gitignore`, ...) refuse Python's "w" modes with
  `PermissionError`; open them with `"r+b"` and truncate.
- `scripts/config.py` is copied into snapshot tests with only the files of `copy_app_checker` in
  `pyapp_tools/tests/src/test_git_snapshots.py`. Import nothing else at its top.
- Files outside `DONT_CHANGE` have a copy in `data/project_files`. After changing one, run
  `update_project_files.bat` and commit both.
- `code/pyapp/developer_settings.py` and `data/developer_settings_default.py` must match in settings,
  values and comments; only the defaults file has type annotations.
- Every launcher change needs an entry in `CHANGELOG.md`, under the newest dated heading.
- Asked for release notes, follow [docs/RELEASE_NOTES.md](docs/RELEASE_NOTES.md).
- The `PROTECTED_*` lists in `pyapp_settings.py` are what existing projects rely on: add entries
  freely, but removing or renaming one needs a MAJOR version.

## Adding a setting

1. Add it to `code/pyapp/developer_settings.py` and `data/developer_settings_default.py` with the same
   comment, then run `update_project_files.bat`.
2. Validate it in `scripts/config.py` (`validate`; path texts, shortcut names and lists have
   shared loops).
3. Add it to `PROTECTED_SETTING_NAMES`.
4. Document it in the root `README.md` if people set it, and in `CHANGELOG.md`.
5. Tests that build settings as a `SimpleNamespace` may need it: search for a sibling setting.

## Removing or renaming a setting

1. Remove or rename it in `code/pyapp/developer_settings.py` and `data/developer_settings_default.py`,
   then run `update_project_files.bat`.
2. Remove it from `scripts/config.py` (the bool/list name tuples and `validate`) and from the code
   that reads it; search the launcher for its name.
3. Take it off `PROTECTED_SETTING_NAMES` (a MAJOR version; see Rules for the baseline).
4. Update references in the root `README.md`, `code/pyapp/README.md` and the tests that name it.
5. In `CHANGELOG.md`, say what projects do: e.g. "Delete the line from `developer_settings.py`".
   An unknown setting is ignored, so an old line does no harm, but it no longer does anything.

## Adding a shortcut, entry batch or icon

1. Add `B\<name>.bat` (CRLF). Shortcut targets get one letter, because the path counts against
   Windows' length limit; other entry batches can have a descriptive name.
2. Add its `LAUNCHER_*` constant and `PROTECTED_PATHS` entry. `test_template_contract.py`
   checks both; a new folder of `.cmd` files outside `DONT_CHANGE` goes into its
   `scripts_outside`.
3. Add a row to `shortcut_definitions` in `scripts/desktop/shortcuts.py`, the kind to
   `SHORTCUT_KINDS` and the name setting to `SHORTCUT_NAME_SETTINGS` in `scripts/config.py`.
4. For an icon: the overlay PNG in `data/icons` (no tile of its own, the generator adds it), `*_ICON_PATH`, `SUB_ICONS`,
   `ICON_GENERATION_SETTINGS` in `scripts/actions/gen_icons.py`, `ICON_FILES` in
   `scripts/actions/create_project_files.py`, `PROTECTED_PROJECT_FILES` and the table in
   `code/pyapp/icons/README.md`. Then regenerate the icons.
