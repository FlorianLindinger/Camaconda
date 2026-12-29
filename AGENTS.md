# AGENTS.md

## This app

Camaconda is a live beam profiler for lab and thermal cameras (PySide6 GUI).

- **Layout:** [code/README.md, "Code layout"](code/README.md#code-layout). `code/main.py` starts the GUI;
  `code/src/core` (state, acquisition threads, saving), `code/src/analysis` (fits, ISO 11146
  moments, processing), `code/src/gui` (main window and its parts in `window/`, the tabs in `panels/`, `sidebar/`
  sections).
- **Toolkit:** the reusable widgets, threads and log messages come from PyApp-Template
  (`from pyapp.DONT_CHANGE.toolkit...`); see [its README](code/pyapp/DONT_CHANGE/toolkit/README.md).
  Look there before writing a widget. Never change it here: improve it in PyApp-Template, which also has its tests.
- **Cameras:** one folder per type in `code/cameras`; read
  [code/cameras/README.md](code/cameras/README.md) first. A new type starts as a copy of
  `code/cameras/template_company_series/`. A type's extra packages are declared in its
  `camera.py` (`pip_requirements`) and installed on demand, not in `developer_settings.py`.
- **Settings:** the app's own constants (paths, colors, update rates) are in `code/src/config.py`.
  There is no `code/settings.py` (`user_settings_path = ""`). GUI state and camera
  calibration are in `Documents\Camaconda` (`gui-state.json` and `cameras`), through
  `code/src/gui/saved_state.py`.
- **Saved files:** captures, logs and crash logs go to `Documents\Camaconda` (`CAPTURES_DIR` in
  `config.py`; `user_state_mode` and `open_folder_path` in `developer_settings.py`). Tests
  redirect these folders, and `saved_in(folder)` in `tests/helpers.py` opens a profile for a window.
- **README pictures and videos** are on the `media` branch, not in the release ZIP. After a visible change of the
  interface, make them again in a worktree of that branch beside the repository
  (`git worktree add ../Camaconda-media media`). People double-click `code/Make README media.cmd`. From `code`, run
  `pyapp\generated\.venv\Scripts\python.exe -m src.readme_media ..\..\Camaconda-media`. Look at each file before you
  commit it there. Push only when asked: the README on GitHub shows the new files at once.
- **Python 3.12** on purpose: vendor camera SDK wheels (PySpin, ...) lag behind new Python
  versions. Do not raise `python_version`.
- **Release:** before the developer tool `release-app`, set `version` and `date-released` in
  `CITATION.cff`. A test compares them with `app_version` and the changelog. After a package change, check that the
  license part of `README.md`, `THIRD_PARTY_NOTICES.md` and **Advanced → Licenses…** still name all of them.
  Build the `.exe` by hand on `main` (**Compile app** on GitHub), test it with a camera and attach that file: a tag
  starts no build.
- **Python 3.10:** the GitHub checks also run all tests on it, with the newest packages that `packages`
  allows (`test_python_versions`), because users may run the app in their own environment. Keep the
  README's `pip install` line in step with `packages`. On your PC: `run-tests --python 3.10`.
- **Launcher, checked 2026-12-29:** the build from PyApp-Template commit `c67960f` differed from the released 2.5.0 in
  85 files, so the released files were installed. `code/pyapp/DONT_CHANGE` is identical to tag `v2.5.0`.
- **Tests:** pytest in `code/tests`, with the simulated camera and Qt offscreen: no camera or
  display needed. The full suite takes several minutes (mostly `test_gui_*.py`). For interface
  changes, select the tests by name, e.g.
  `code\pyapp\DONT_CHANGE\B\run.bat dev run-tests -q tests/test_gui_bars.py -k status_bar` (paths start in `code`).
  They run in 3 processes (`app_test_workers`): a test must not share files or settings with others.
- **Hooks:** `git_hooks = ["leaks", "ruff", "pyrefly"]` checks each commit. Push tests run once
  through PyApp's `test_runs` setting in `code/pyapp/developer_settings.py`. Development
  branches run tests marked `@pytest.mark.smoke`. Main, tags and GitHub Actions run all
  automatic tests. To reproduce a development push, use
  `code\pyapp\DONT_CHANGE\B\run.bat dev run-tests --suite smoke`.

## PyApp-Template

**In PyApp-Template itself**, follow [the maintainer guide](code/pyapp/DONT_CHANGE/AGENTS.md)
even for files outside the launcher. The app instructions below also apply to the example app.

**In an app**, never edit `code/pyapp/DONT_CHANGE/`. Updates replace the launcher.
Report problems via `code/pyapp/bugs_and_feature_requests/Report PyApp-Template problem.cmd`.
Never hand-edit `code/pyapp/generated/`, including `pyproject.toml` and `uv.lock`.

### Token efficiency

- Start with targeted searches and diffs. Read relevant sections and check summaries first.
  Expand only when needed, especially to diagnose failures.
- Reuse context and results while inputs and conditions still match. Keep updates brief.
  Never skip required checks or compromise correctness or safety to save tokens.
- If a fresh agent session would save substantial context, for example for a large unrelated
  task in a long conversation, flag it before starting substantial work. Ask whether to
  continue here and offer a copy-ready prompt for a fresh session. Include the goal,
  repository, constraints and any verified progress the next agent needs.
- If this only becomes clear after finishing, suggest a fresh session for the follow-up
  and offer the same handoff. Keep working here when the existing context is useful.

### App files and commands

- App code lives in `code/`. `main_script_path` in `code/pyapp/developer_settings.py`
  selects the entry point (normally `code/main.py`). Set app metadata, Python, packages
  and launcher behavior there. `code/pyproject.toml` configures checks and tests.
- Define shipped defaults in `code/pyapp/default_settings.py`. The editable file is `code/settings.py` in
  portable mode. App code reads the active file with `import settings`.
- Keep Windows `.bat` and `.cmd` files CRLF.

From the repo root in PowerShell, set the following once per session. Pass required arguments
because closed input cancels prompts. In cmd use the batch path directly and
`set PYAPP_ENTRYPOINT_NO_PAUSE=1`.

```powershell
$env:PYAPP_ENTRYPOINT_NO_PAUSE = '1'
$run = '.\code\pyapp\DONT_CHANGE\B\run.bat'
```

- `& $run dev status` shows the environment, shortcuts and launcher diagnostics.
  Run `& $run setup` if `code\pyapp\generated\.venv\Scripts\python.exe` is missing,
  after moving the folder or after shortcut changes. After changing `code/pyapp/icons/icon.png`,
  run `& $run icons` then Setup.
- Edit `packages` or use `& $run dev add requests "numpy>=2"` or `& $run dev remove requests`.
  `& $run dev list-packages` shows drift from `uv.lock`.
  `& $run dev sync` restores locked versions and removes temporary installs.
  Never use `pip install` or `uv pip install` in the app environment.
- **Only on request** change `python_version` or run `dev change-python`, `dev make-self-contained`,
  `dev update-launcher`, `dev update-app`, `dev remove-shortcuts`, `dev release-app` or `compile-app`.
  These can replace files or environments, remove shortcuts, commit or tag.
  See [developer tools](code/pyapp/README.md#developer-tools) or `code/pyapp/Open Developer Tools Menu.cmd`.

### Verify app changes

- Do not revert, stage or commit changes you did not make. Exception: include the owner's edits of
  `code/pyapp/TODO.md` in your next commit, unchanged, without asking.
- Fix type and lint findings properly. Do not add `Any`, casts, ignores or `noqa` only to silence them.
- Tests write files to `tmp_path` or `tempfile`, never into the repository.
- Report only checks that ran. Separate existing failures from new ones.
- Append pytest or unittest selectors to `& $run dev run-tests -v` for focused checks.
  For bug fixes add or extend `test_*.py` in `code/tests/` or the configured pytest location.
  Test GUI logic without opening a blocking window. For a window made with the toolkit, start with its
  [ready-made tests](code/pyapp/DONT_CHANGE/toolkit/README.md#test-your-window).
- For quick checks use `& $run dev run-tests --suite smoke`. Mark fast unattended tests
  `test_smoke_...` or `@pytest.mark.smoke`. `standard` adds unmarked tests, `all` adds slow ones.
  Use `--suite manual` for interactive tests. With empty `test_runs`, plain discovery can
  include manual tests. `& $run dev test-preview` shows working tree counts and
  [selection rules](code/pyapp/README.md#test-selection).
- Finish with `& $run dev check-ruff-pyrefly` once for lint, format and types.
  Run `& $run dev run-tests --suite all` once at the end only for changes to shared code,
  calculations or saved data. Skip the full run if a hook covers it. Rerun only failures.
- For app failures read the newest traceback in `crash logs/` and output in `logs/`
  (installed mode: in `user_data_folder`). Check adjacent `*_variables.txt` for locals
  (auto-saved up to 1 MB, larger on request).
  Check `code/pyapp/DONT_CHANGE/tmp/diagnostics.log` for suppressed launcher errors.

### Integration and delivery

- `code/` is on the import path. Resolve paths from `__file__`. For direct runs like
  `code\pyapp\generated\.venv\Scripts\python.exe code\main.py`, read
  [launcher variables](code/pyapp/DONT_CHANGE/README.md#what-the-app-gets) with fallbacks
  like `os.environ.get("PROGRAM_NAME", "My App")`.
- Prefer `import pyapp_api` for Windows integration, shutdown (`on_stop`), dialogs, tray,
  progress, feedback, updates and the folder for saved files (`data_folder()`). [Helpers](code/pyapp/DONT_CHANGE/app_api.py) are safe
  without the launcher. In GUIs run `notify` and package operations on a background thread.
- For PySide6 GUIs, check [what the optional toolkit offers](code/pyapp/DONT_CHANGE/toolkit/README.md#what-it-offers) before writing windows,
  sidebars, value fields or worker threads; its `demo.py` has an example of each. Import it as `pyapp.DONT_CHANGE.toolkit.<module>`. Change its widgets by
  subclassing them in the app, never in its folder.
- Print or log to stdout/stderr. Avoid duplicate log files. Never hide exceptions to avoid crash reports.
- For missing build data or dynamic imports set `include_data_files` or `include_packages`
  under `all-windows-builds` in `code/pyapp/compilation/modifiable_presets.json`.
- Fix `git_hooks` findings. Never use `--no-verify` unless asked. Test hooks check staged
  files on commit and submitted commits on push.
- Commit changes to `code/pyapp/generated/` files `uv.lock`, `.python-version` and
  `auto_generated_icons.json` with the change that generated them.
  Never commit `.venv/`, `browser_terminal_key.txt`,
  `logs/`, `crash logs/` or `compilation/output/`.
- Record user-visible changes under `## unreleased` in the changelog for the release that ships them.
  In PyApp-Template itself, use [the launcher changelog](code/pyapp/DONT_CHANGE/CHANGELOG.md)
  for all template maintenance, including the bundled example app (`code/main.py`), generated
  project files and launcher settings. The root `CHANGELOG.md` is the app release log supplied
  to downstream projects. Use it for user-visible changes when developing a downstream app.
  Follow [app release notes](code/pyapp/DONT_CHANGE/docs/RELEASE_NOTES.md#release-of-an-app).
