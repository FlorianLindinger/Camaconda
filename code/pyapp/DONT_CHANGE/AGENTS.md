# PyApp-Template maintainers

**In an app** (`program_name` differs from `"PyApp-Template"` in `code/pyapp/developer_settings.py`),
never edit this folder. Updates replace it. Follow [root AGENTS.md](../../../AGENTS.md) and report
launcher issues via `code/pyapp/bugs_and_feature_requests/Report PyApp-Template problem.cmd`.

**In the template**, use these rules for launcher and template changes. Paths below are relative
to `code/pyapp/DONT_CHANGE/` unless marked otherwise.
See [startup](README.md#what-happens-when-you-start-the-app) and [file map](README.md#every-file).

## Before editing

- Keep launcher code Python 3.8 compatible and standard-library only. It runs before package
  installation. `scripts/app_api/app_api_support.py` and `scripts/app_api/app_api_jobs.py`
  also run under the app's Python.
- Limit `scripts/settings/config.py` top-level imports to modules available in the snapshot fixture
  (`copy_app_checker` in `pyapp_tools/tests/src/snapshot_fixture.py`).
- Keep `browser_terminal/` self-contained: copied into another project, the folder must still work. Use only the
  standard library and imports within the folder, and pass launcher values in as arguments or environment
  variables. The same applies to `scripts/standalone/` (rules in its README). `test_files.py` checks both.
- `toolkit/` is for apps, not for the launcher, which must never import it: Python 3.8+, PySide6 and NumPy, with its
  own `ruff.toml` and `pyrefly.toml`. Import siblings relatively and nothing else. After changes run
  `& "$tools\checks\single\test_toolkit.bat"`. Record changes in `toolkit/CHANGELOG.md`,
  renamed or removed parts first, and mention breaking ones in the launcher changelog too.
- Put private helpers below `# --- Private helpers ---` unless needed at import. Use NumPy docstrings.
- Preserve line endings per file (`.bat` and `.cmd` require CRLF). Prefer byte edits.
  Windows files hidden by `hide_root_items` can reject `"w"`. Use `"r+b"` and truncate.

## Commands and checks

From the repository root in PowerShell, set `$env:PYAPP_ENTRYPOINT_NO_PAUSE='1'` and
`$tools = '.\code\pyapp\DONT_CHANGE\pyapp_tools'`. Close stdin to exit batch repeat prompts.

- `& "$tools\tests\run_all.bat" test_settings.py` runs selected files or groups. Omit
  selectors for all launcher tests. Add a regression test for bug fixes.
- `& "$tools\checks\single\verify_launcher.bat"` runs Ruff lint/format, strict Pyrefly and a Python 3.8 check (mypy)
  targeting 3.8. `--fix` applies Ruff fixes and formatting.
- `& "$tools\checks\check_quick.bat"` runs static checks and regular tests.
  Development pushes default to smoke.
- Add only the checks in `checks\single` that the change can affect. `check_all` (VMs, compilers) is for the final
  version of a release, unless the user asks for it.
- For direct runs use `PYAPP_PYTHON` from `tmp\runtime.cmd` after Setup or first launch,
  e.g. `& $python -B -X utf8 "$tools\tests\src\run_regressions.py" -q -j 0 test_settings.py`
  with `$python` set to that path.
- Reproduce CI failures with that job's Python and dependency versions before changing code.

After editing tracked files outside `DONT_CHANGE` (except `.ico`), run
`& "$tools\maintain\update_project_files.bat"`.
Use `--check` to verify `data/files/`. Commit both copies together.
Record template changes under `## unreleased` in [the launcher changelog](CHANGELOG.md),
including changes to the bundled example app, project files and launcher settings. The root
`CHANGELOG.md` is the starter release log for downstream apps. Its mirror in `data/files/`
ships that same starter file.

## Compatibility

Removing or renaming any `PROTECTED_*` entry in `pyapp_settings.py` requires a MAJOR version.

**Settings**

1. Match names, values and comments in `../developer_settings.py` and `data/developer_settings_default.py`.
   Only defaults have annotations. Sync project files as above.
2. Update `scripts/settings/config.py` (shared name tuples), `scripts/settings/settings_validation.py` (`validate`), consumers and
   `PROTECTED_SETTING_NAMES`. Search for the old name or a sibling setting in `SimpleNamespace` fixtures.
3. Update tests. Document user-facing settings in `../MANUAL.md`. For renames or removals
   also update `../README.md` and give migration steps in the changelog. Unknown settings are ignored.

**Entry batches, shortcuts and icons**

- Add `B\<name>.bat`, its `LAUNCHER_*` constant and `PROTECTED_PATHS` entry. Use single letters
  for shortcut targets to limit path length. Register new external `.cmd` folders in
  `scripts_outside` in `pyapp_tools/tests/src/test_template_contract.py`.
- For shortcuts update `shortcut_definitions` in `scripts/desktop/shortcuts.py` and
  `SHORTCUT_KINDS` and `SHORTCUT_NAME_SETTINGS` in `scripts/settings/config.py`.
- For icons add an untiled overlay PNG to `data/icons/`. Update `*_ICON_PATH`, `SUB_ICONS`
  and `PROTECTED_PROJECT_FILES` in `pyapp_settings.py`,
  `ICON_GENERATION_SETTINGS` in `scripts/actions/gen_icons.py`,
  `ICON_FILES` in `scripts/actions/create_project_files.py` and `../icons/README.md`.
  Regenerate with `& "$tools\..\B\run.bat" icons`.

## Releases

Follow the [release checklist](docs/RELEASE_CHECKLIST.md) for evidence, reruns and full checks
on a clean commit. Follow [release notes](docs/RELEASE_NOTES.md) when writing them.
The [PyPI CLI](docs/RELEASE_CHECKLIST.md#publishing-the-cli-on-pypi) has the same
version as the launcher, but its own publication step. Publish only when authorized.

### Publishing the CLI

The PyPI CLI has the version of the template release and is published after every one, even if the
CLI did not change. `release.bat` sets it in [the CLI's pyproject.toml](pyapp_tools/cli/pyproject.toml):
never raise it on its own. A fix of the CLI alone is a PATCH release of the template. Follow the
[PyPI section of the release checklist](docs/RELEASE_CHECKLIST.md#publishing-the-cli-on-pypi)
to publish on `main` and smoke-test the exact package version.
