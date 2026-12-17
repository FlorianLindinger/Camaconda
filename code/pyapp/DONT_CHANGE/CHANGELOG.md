# PyApp-Template launcher changelog

Changes of this `DONT_CHANGE` folder. Versions follow Semantic Versioning as described in
README.md ("Versions"); `LAUNCHER_VERSION` in `pyapp_settings.py` names the current one.

## 0.0.1 - unreleased

The first versioned release; it contains every change below.

### 2026-12-16

- Apps can choose test suites for commits, pushes, main, CI and a weekly schedule with
  `test_runs`. Developer Tools offers the same suites and explicit manual tests. Named
  suites fail on empty selection. Configured push tests skip documentation-only updates.

### 2026-12-14

- The root `AGENTS.md` starts with an empty "This app" section for the app's own rules; the
  template's part follows under "PyApp-Template", so it can be replaced with a newer copy. Setup
  never overwrites an existing `AGENTS.md`: move your own notes into "This app" to use this.

- AGENTS.md: an orientation section (where the code map is, which Python runs the tools), a
  checklist for removing a setting, and the variable-values file beside crash logs.

- The crash window shows a numbered menu ("What now?") instead of a line of letter choices: open
  the crash log, open or copy the variable values, copy the report, report the problem, report it
  to PyApp-Template, and restart the app. Enter still closes the window. The missing-package menu
  offers the same choices before "Quit".

- Variable values no longer go into the crash log, which people send to the developer. They are
  saved beside it as `<crash log name>_variables.txt` right after the crash, when at most 1 MB;
  a larger snapshot is saved only when chosen, and the menu shows its size.

- Prompts drop the leading "?"; menus ask "Choose a number (Enter = ...)".

- The jump list's "Minimize to tray" hides the terminal and the app's own windows together, behind
  one tray icon; restoring brings them all back, the app's window in front. Before, it hid only the
  terminal (or, without one, the app's first window).

- Removed the setting `replace_minimize_with_minimize_to_system_tray`: the jump list's "Minimize
  to tray" does this on request. Delete the line from `developer_settings.py`.

- Removed the setting `crash_report_date_format`; crash reports use `CRASH_REPORT_DATE_FORMAT` in
  `pyapp_settings.py`. Delete the line from `developer_settings.py`.

- `developer_settings.py`: rarely needed settings moved to ADVANCED (more package sources,
  Ctrl+C handling, print postfixes, browser terminal address, Windows Terminal tab color, bringing
  the window forward, the tray notification, jump list titles, hidden root items, uv and Python
  installation, app check exclusions).

- The pre-push hook skips Ruff, Pyrefly and the launcher tests when the pushed commits change only
  `.md` files; the full check still runs them.

- Setup applies the Windows hidden attribute to root entries configured in `hide_root_items`.
  Use `True` to hide an item or `False` to make it visible again.

- Setup shows the app and launcher versions on consecutive lines below the banner.

- `taskbar_jump_list` uses an ordered dictionary with `"on"` and `"off"`. Shortcuts and
  separators also accept `"auto"`. List launch modes individually and number separators. Setup collapses
  neighboring separators after skipping hidden entries. Existing lists still work, and
  `jump_list_labels` provides titles for the launch modes and Stop.

- New settings `print_postfix`, `input_postfix`, `log_print_postfix` and `log_input_postfix`: text
  (with date codes, like the prefixes) at the end of each printed line and after each input prompt,
  in the window and in the log.

- Output that bypasses Python's `print` (C extensions such as Qt, child processes) gets the print
  prefix in the window too, not only in the log.

- The jump list's "Always on top" switches only the app's windows when it has any, else its
  terminal, and a notification says the new state ("Always on top: ON" / "OFF"). Its icon is a
  larger pin without the window behind it, readable at small sizes.

- The default jump list shows "Restart" and "STOP" in their own section below "Check for updates".

### 2026-12-13

- The jump list's "Check for updates" shows its answer in a terminal window instead of a
  notification, with the new release's notes (the first 30 lines), and offers to open the release page. When it cannot check, it says why: no
  internet, a timeout, a failed secure connection, GitHub's hourly limit, no published release,
  a tag that is no version, or a missing `app_version` or repository.

- An app can replace a shortcut icon's symbol with its own PNG next to `icon.png`, named after
  the icon plus `_symbol` (`folder_symbol.png` for `folder.ico`). The jump list then shows that
  symbol alone, like its bundled ones (made into `generated/jump_list_icons/` by Setup).

- New jump list entry `"always_on_top"` (in the default list): "Always on top (on/off)" keeps the
  running app's windows, whatever GUI framework made them, above other windows, or its classic
  terminal when it has no window; a second click ends it. The last choice is remembered per PC,
  separately for app windows and terminal (`generated/always_on_top.json`), and wins over the
  settings at the next start; clicked while the app is not running, it switches only that. New setting
  `app_window_always_on_top` puts the app's windows on top from the start.

- The jump list shows shortcuts without the program name ("Settings" instead of "App (Settings)").
  New setting `jump_list_labels` sets any title; it lists the fixed ones, and shortcuts left out
  follow their names (`<folder>` as in the shortcut names).

- New artwork for the Crash-Logs symbol (a bug) and the Edit-Code symbol (an outlined `</>`).
  Apps that keep the previous generated `crash_log.ico` or `open_code.ico` are asked once
  whether to replace it when they regenerate their icons.

- Setup adds no app workflows (`github_actions`) in PyApp-Template itself, which tests with its own
  `pyapp-template-*.yml`, and removes any found there.

- `code/pyapp/README.md` links to the template's README sections in
  `DONT_CHANGE/data/project_files/README.md`, so they also work in an app, whose root README is its own.

- New setting `terminal_title` (default `program_name`): the title of the app's terminal, so it
  can differ from the app's own windows.

- Fixed two local package tests when Windows uses a short path for the temporary folder.

- Fixed the graceful shutdown test annotation for Python 3.8 compatibility.

- Set `requirements_path = "../../pyproject.toml"` with an empty `packages` block to read
  project dependencies directly. `dependency_groups` selects groups or extras. PyApp keeps
  its generated lock and blocks package-list edits when the external project owns the list.

- `keep_awake()` tracks overlapping system and display requests per thread. Ending one block,
  even on an exception, preserves the requests of the remaining blocks.

- `pyapp_api.runtime_info()` returns a `RuntimeInfo` snapshot with app and Python versions,
  paths, launch mode, run ID and UTC start time. Use `as_dict()` for JSON metadata and
  `include_packages=True` to collect installed versions. Direct runs use developer settings.

- `install_packages`, `add_packages` and `remove_packages` accept project, local and temporary
  scopes. Local requirements survive sync and rebuilds in `generated/local_packages.json`.
  The launcher checks them against locked versions and shows them in status and package reports.

- Apps can register `on_shutdown_requested`, report progress with `set_shutdown_status` and call
  `shutdown_complete` before Stop, tray Stop or replacement sends the usual close request.
  Cleanup has a 30-second limit. Windows sign-out and execution timeouts keep their own limits.

- Manual app checks, Git hooks and GitHub Actions show Pyrefly warnings and continue when there
  are no errors. Clean hooks stay quiet. Use `--fail-on-warnings` for stricter manual app checks.
  Existing `--allow-warnings` commands still work.
- App Pyrefly checks in the developer tools, Git hooks and GitHub Actions use the same temporary
  pytest setup as `run-tests` when the project configures pytest and the app lacks it.
- Include `FRAMEWORK_REVIEW.md` in the project files bundled with the launcher.

### 2026-12-08

- Generated leak workflows report on merge groups. All-branch workflows skip queue-created push
  events so each group runs once per workflow.
- New apps default to `leaks-main` and `checks-main` in `github_actions`. Release builds are opt-in.
- Generated leak workflows run PyApp and Gitleaks. Gitleaks uploads redacted SARIF and reads an
  optional per-app `.github/.gitleaksignore`.
- `github_actions` accepts `leaks-main`, `leaks-all`, `checks-main`, `checks-all`, `compile-main`
  and `compile-all`. Existing names and generated workflow filenames keep working.
- The launcher's own tests pass inside an app made from the template: the settings tests use a copy of the default settings, the example-app test runs the template's copy of the example, and the multiprocessing test no longer depends on how the processes' output interleaves.
- The answers to the package-file offers are kept in `code/pyapp/package_files_seen.json` (committed, kept by launcher updates) instead of per PC in `generated/`, with project-relative file names and line-ending-independent hashes: other PCs and checkouts are not asked again. Answers saved in `generated/` before are asked once more.
- The dev tool `test` (the launcher's own tests) is no longer in the developer menu; `pyapp_tools/tests/run_all.bat` still runs it (`COMMAND_LINE_ONLY`).
- The project `.gitignore` also ignores `.pytest_cache/` (pytest's cache, e.g. from `run-tests`).
- The no-terminal splash stays until the app's first window shows (or the app ends, at most
  `SPLASH_APP_WINDOW_WAIT_SECONDS` = 30 s after it started) instead of closing at the handoff: the
  watchdog writes `app-window-shown` into the run folder (`APP_WINDOW_SHOWN_FILE_NAME`).
- The dev tool `run-tests` follows the project's own pytest configuration (`pytest.ini`,
  `[tool.pytest...]` in `pyproject.toml`, `tox.ini`, `setup.cfg`) and runs pytest from the project
  folder; without pytest in the app's packages, uv adds it for that run only. It always passes
  `--ignore` for `code/pyapp`, so a configuration without `testpaths` does not collect the
  launcher's own tests. The `"tests"` hook and the `"checks"` workflow run the same way.
- An app ending with exit code 0 but without the launcher's report (for example `os._exit(0)`)
  counts as a normal end, with a note in the log; other such ends name `os._exit()` as a cause.
- The icon generator replaces the template's own shipped icons without asking, for example after
  the launcher was copied into an existing app.
- `code/pyapp_api.py` star-imports `app_api`, so helpers of newer launchers need no change to it;
  a file-wide Ruff exemption keeps a project's Ruff quiet about it.
- Setup's package-files prompt highlights that a choice is needed and words the replace option
  more clearly.
- README: a "Move an existing app" section. LICENSE.md: no longer calls the project a template
  and no longer calls the backend files dual-licensed.
- New dev tool `check-migration` (`scripts/dev_tools/migration.py`): pip installs from the app's
  code, `os._exit()`, tests that `run-tests` would miss, and checker settings in the project or
  code folder (`pyproject.toml`, `ruff.toml`, `pyrefly.toml`, mypy, Pyright) that would check the
  launcher. For Ruff and Pyrefly it offers to add the launcher's exclude, with paths relative to
  that file. Setup runs it once per project folder (`generated/migration_checked.txt`) and shows
  only findings.
- The app checks (`check-pyrefly`, the `"pyrefly"` hook, the `"checks"` workflow) exclude the
  launcher's folders also when the project's own Pyrefly configuration does not; they then need
  Pyrefly 1.5 or newer (fetched through uv when the installed one is older).
- New `git_hooks` choice `"pyrefly"`: Pyrefly errors (not warnings) in the app's files before each
  commit, with the app's environment and the project's `pyrefly-baseline.json` if there is one. The
  hooks use the uv the launcher found (`tmp/runtime.cmd`) to fetch Ruff and Pyrefly.
- `developer_settings.py`: the shortcut names moved up below Program as "Shortcuts", and
  `<folder>` in a shortcut name stands for the last folder of `open_folder_path` (default
  `f"{program_name} (<folder>)"`, e.g. "(Captures)"; "(Folder)" without one).
- Setup's package-file offers leave out developer tools (pytest and its plugins, Ruff, Pyrefly,
  pre-commit, mypy, ...): they would ship to every user, and `run-tests` brings pytest itself.

### 2026-12-07

- The `(No-Terminal)` shortcut, its jump list entry, its pinned-window relaunch command and a
  `no_terminal` Windows sign-in shortcut start `conhost.exe --headless`, so a usual start shows no
  launcher console at all. Such a start takes only the fast paths; a first start, changed packages or
  Python, and every launcher failure start again in a visible, minimized console (`PYAPP_HIDDEN_START`,
  `PYAPP_VISIBLE_RESTART` in `scripts/bootstrap/run.bat`). The Settings, Edit-Code, Logs, Crash-Logs
  and open_folder shortcuts and jump list entries start the same way (their `B\*.bat` set
  `PYAPP_MAY_START_HIDDEN=1`); Stop keeps its visible console. Run Setup to update existing shortcuts.
- Use singular or plural wording in Stop messages based on the number of instances.
- Use the launching batch or CMD filename as the terminal title for checks, tests and other tools.
  Internal shortcut batches use readable action titles. Startup failures and the launcher update
  window also have descriptive titles.
- Include the template's configured Python in the version matrix, synchronize the browser terminal CPU
  probe with its child process and keep developer test commands from renaming the checks console.
- Store jump list icons and their PNG sources directly in `data/icons/` and remove obsolete overlays.
- Use the jump list artwork as overlays on matching project shortcuts.
- Give Logs and Crash Logs matching document-in-folder jump list icons.
- Give Minimize to tray a bottom-right arrow icon.
- Use the Windows Explorer icon for Open project folder and the purple icon for the custom folder.
- Add Edit-Code next to Settings in the default taskbar jump list.
- Redraw the tray, restart and settings jump list symbols and give Restart a larger white play symbol.
  Keep the original Stop artwork.
- Put Windows and Linux builds in `code/pyapp/compilation/output/`.
- Add a GitHub group to Developer Tools for app problem reports, feature requests and release checks.
- Expose the standalone jump list icons to the app through JUMP_LIST_*_ICON_PATH variables.
- Keep the project-copy Git helper's annotations readable on Python 3.8, make the browser terminal test
  independent of the host console and run disposable compilation preset checks in a temporary folder.
- Jump list shortcuts with matching subicons use standalone ICOs bundled with the launcher.
- Added `pyapp_tools/maintain/regenerate_jump_list_icons.bat` to rebuild the bundled ICOs from their source PNGs.
- The build's temporary compiler packages (`.nuitka-build-*`) go to the PC's temp folder instead
  of the build output, so an interrupted build leaves nothing in the project; the output folder if that fails.
- The jump list's own tasks (minimize to tray, restart, report a problem, request a feature,
  check for updates) get their own icons in `data/icons/`.
- `data/dev_settings_default.py` is now `data/developer_settings_default.py`; the launcher update
  still reads an older launcher's file under the old name.
- `issue_repository` is now `github_repository`, and also the repository for update checks:
  `app_update_repository` is replaced by `check_for_app_updates = True` (on by default; needs
  `app_version` and a GitHub repository, else silently off). New `problem_reports` and
  `feature_requests` (both `True`): switched off, the crash window's *i*, the jump list entries,
  `pyapp_api.report_issue` and the `report\` app files offer nothing.
- Jump list entry `"check_for_updates"` (in the default list): asks GitHub now for a newer release
  of the app and answers in a notification; left out without `check_for_app_updates`. New
  `B\check_for_updates.bat`.
- Jump list entry `"restart"` (in the default list): stops the app and starts it again the same way
  (new `B\restart.bat`). The default list now ends with `"START_MODES"` (upper case like
  `"SEPARATOR"`; `"start_modes"` still works), right above the button's own way to start that
  Windows always adds. Setup no longer prints the jump list entries.
- `generated/auto_generated_icons.json` records only icons made from the app's own `icon.png`;
  icons of the default picture can always be built again, and without such icons the file is
  removed.
- `B\A.bat` is now `B\batch_shortcut.bat` and `B\T.bat` is `B\minimize_to_tray.bat`: only
  shortcut targets keep one-letter names. Run Setup once, so `batch_shortcuts\` and the jump
  list point at the new names.
- Issue reports: the bug form's version field gets the app's and the launcher's version, Python,
  Windows and how the app was started, from `pyapp_api.report_issue()`, the crash window and the
  jump list. The crash window's report is cleaned of secrets and personal data like
  `report_issue()`'s, and has the versions too. `report_issue()`'s full report lists the app's
  packages with their versions.
- The jump list's *Report a problem* / *Request a feature* run the new `B\report.bat`
  (protected), which builds the address on every click instead of at Setup.
- New `code/pyapp/report`: `.cmd` files that open a problem report or feature request for the
  app or for PyApp-Template; the template ones open the plain form when the launcher cannot start.
- An error in the launcher's own code can be reported to PyApp-Template: the crash window offers
  `t` when the error was raised in `DONT_CHANGE`, and a failing launcher tool prints a prefilled
  issue link.
- New `folder.ico` (`FOLDER_ICON_PATH`) for the Folder shortcut: a purple folder with an arrow.
- The jump list's line is written `"SEPARATOR"` in `taskbar_jump_list`, so it stands out from
  the entries; `"separator"` of existing settings files keeps working.
- New settings `open_folder_path` (default `""`: off) and `open_folder_shortcut_name` (default
  `"<program_name> (Folder)"`): a shortcut that opens one folder of the app, e.g. where it saves
  captures, in Explorer and creates it if needed (`B\F.bat`, protected). It reads the path on
  every click. The new shortcut kind `"folder"` works in `desktop_shortcuts` and
  `taskbar_jump_list` (in the default list, after `"project_folder"`; left out while off).
- `package-files`: "Replace" writes git and URL sources as direct references, like the other
  choices. Poetry's `^` and `~` keep their upper bound (`^1.2` becomes `>=1.2,<2`) and `markers`
  are kept. Requirements of one package with different environment markers are all offered.
  Constraints that cannot be carried over (`||`, `python =`, lists of constraints) are named before
  the question. Declining the final "Replace" question writes no package index and asks again next time.
- Update checks: a pre-release sorts before its final release (`2.0rc1` < `2.0`), and trailing zeros
  do not count (`1.0.0` equals `1.0`); this applies to `update-launcher` and `pyapp_api.check_for_update()`.
- `update-launcher`: when copying the local caches fails after the swap, the window says that the new
  version is active and where the caches are, instead of reporting the folder as unchanged.

- New `Create missing project files.cmd` in `DONT_CHANGE`: turns a download of only the launcher
  into a project. It moves the folder to `code\pyapp\DONT_CHANGE` when it is elsewhere, then
  creates each missing file of the template outside `DONT_CHANGE` and lists the existing ones as
  skipped. The files come from `data/project_files`, a committed copy of the template's files
  outside `DONT_CHANGE`, so a release is not needed. `pyapp_tools/maintain/update_project_files.bat`
  keeps it up to date; `check_all` and the tests fail when it is not. The `.ico` files are left out
  (about 1 MB of 1.1 MB) and built from `icon.png` instead.
  An existing `.gitignore` or `.gitattributes` is kept, with a warning that lists only the
  template rules it lacks. With Git installed, it also asks Git whether the ignore rules would
  leave out any file that belongs in Git, and names the rule.

- Added portable shortcuts in `pyapp_tools` for the full check, path-length report, startup timing,
  and release tool.
- The launcher's Ruff check also covers import order (`I`), rule-less suppression comments (`PGH`),
  standard-library idioms (`FURB`) and string joining (`FLY`); the comments in `ruff.toml` and
  `pyrefly.toml` are clearer.
- Browser terminal tests check for loopback socket access before starting and report unexpected
  dialogs as test failures, so a failed test cannot leave a browser startup prompt open.
- Git checks build their temporary snapshots from local objects and refs without launching an
  upload-pack shell, avoiding Windows shell startup failures during local clones.
- Launcher and app checks show Pyrefly warnings and fail on them by default. Use `--allow-warnings`
  or `check_all_allow_warnings.bat` to allow warnings while still failing on errors.
- Cleaned up Pyrefly warnings in the public launcher API, including the `keep_awake()` generator annotation.
- The local environment-pin tool manages only its marked ignore block. It no longer migrates the
  unmarked rules used by earlier template checkouts.
- Renamed maintainer tools: `fresh_clone_test` is now `test_fresh_clone` (`.bat` and `.py`), and the
  test group launchers `tests_<group>.bat` are now `run_<group>.bat` in `pyapp_tools/tests`.
- Moved: the launcher's tests from `tests/` to `pyapp_tools/tests/`, with their `tests_*.bat` from
  `pyapp_tools/checks/tests` (deleting `pyapp_tools` now
  removes every maintainer file), the release zips to `pyapp_tools/maintain/zip_releases`, the app
  Git hooks to `data/git_hooks`, and `docs/TODO.md` to `TODO.md` next to this file.
- New `taskbar_jump_list` entry `"minimize_to_tray"` (in the default list): "Minimize to tray" in
  the taskbar button's right-click menu hides the running app's window (the terminal, or a GUI's
  first window) into the system tray, also with `replace_minimize_with_minimize_to_system_tray`
  off; an ordinary minimize then stays ordinary. When the app is not running, a Windows
  notification says so. Not offered on the browser terminal's button. `B\T.bat` runs
  `scripts/actions/tray_program.py`, which signals each watchdog through a named event.
- New `github_actions` choice `"compile"`: on each pushed `v*` tag (or started by hand) GitHub's
  Windows runner builds the app with the preset in `compilation/settings.json`, signs a build
  provenance attestation (`gh attestation verify <file> --repo <owner>/<repository>`) and adds the
  build to the tag's release. In CI, Nuitka may download its helpers without asking.
- New setting `execution_timeout_seconds` (default `None`): a run that takes longer is stopped like
  with the Stop shortcut (asked to close, terminated after `stop_timeout_seconds`) and counts as a
  failure, with crash log, sound and notification, but without `restart_after_crash` or
  `after_interpreter_crash_script`. The log says "Stopped by execution_timeout_seconds".
- `package-files` also takes over more from a `pyproject.toml`: the exact versions in a `uv.lock`,
  `poetry.lock` or `Pipfile.lock` next to it (offered first, "as tested"), git and URL sources from
  `[tool.uv.sources]` as direct references, package indexes (`[[tool.uv.index]]`, `--extra-index-url`,
  Pipfile `[[source]]`), and, each asked separately, `requires-python` as `python_version` (only when
  the current Python does not meet it), `name` as `program_name`, `version` as `app_version`, and
  the missing packages of optional and dev dependency groups. Local path sources are only named.
- New setting `package_indexes` (default `[]`): extra package indexes as `"url"` or `"name=url"`,
  passed to uv as `UV_INDEX`. Addresses with a user name or password are rejected; put credentials
  into uv's own environment variables or keyring instead.
- `app_version` now sits next to `program_name` and defaults to `None`. When set, it is shown below
  the banner and on the splash screen, and the app gets it as `APP_VERSION`.
- Setup (and the new dev tool `package-files`) finds package lists from other tools in the code and
  project folders (`requirements*.txt`, `requirements.in`, `pyproject.toml` incl. Poetry, `Pipfile`,
  `setup.cfg`, `environment.yml`) and offers what to do with packages `packages` lacks: add, install
  without recording, replace `packages`, use the file as `requirements_path`, not now, or don't ask
  again until the files change (per PC, `generated/package_files_seen.json`).
- Crash logs list the app's installed packages and versions below the report (read from the
  environment's package metadata when the report is made; not in the terminal or in issue reports).
- New setting `git_hooks` (default `["leaks"]`): Setup points the app's Git repository at
  `DONT_CHANGE/data/git_hooks` (`core.hooksPath`). `"leaks"` checks the staged changes for secrets and
  personal data before each commit; opt-in `"ruff"` checks the staged app files with Ruff
  (`check_staged_ruff.py --app`), and `"tests"` runs the app's tests before each push. Hooks in
  `code/git_hooks` and `.git/hooks` run afterwards. A `core.hooksPath` set by another tool, and the
  template's own repository, are left alone.
- The `"checks"` GitHub Action also runs the app's tests in `code/tests` on Windows.

### 2026-12-06

- Browser terminal: a gear-menu switch (default `SHOW_RESOURCES` in its `settings.py`, off) shows
  the program's CPU, memory and I/O use next to the status, added up over every process it started
  (`browser_terminal/resources.py`). It is measured every `RESOURCES_EVERY_SECONDS` (2) and only
  while shown; one sample takes a few milliseconds.
- A remembered GUI window placement is applied when Windows creates the window, before it is first
  shown, instead of moving the window after it appeared (`app_window_settings.py`, WinEvent hook).
- The minimize-to-tray notification is no longer repeated after the user has restored the window
  from the tray once in that run.
- Setup removes Windows' download mark from the project's scripts and programs
  (`scripts/desktop/download_mark.py`), so a folder extracted from a downloaded zip no longer warns
  before each `.cmd`. README Quick start explains the first warning and unblocking the zip; the
  release checklist tests a downloaded zip on a clean Windows with Smart App Control on.
- New `pyapp_api.add_packages(*names, permanent=True)` and `remove_packages(...)`: change the app's
  packages while it runs. `permanent=True` records the change in `developer_settings.py` and
  `uv.lock` like the add and remove dev tools; `permanent=False` only installs or uninstalls
  (removed or restored by the next exact sync). Packages the run has imported are not uninstalled.
- `change-python` to PyPy first lists the installed packages without a PyPy or pure-Python wheel in
  `uv.lock` (`scripts/env/pypy_check.py`, offline) and asks before switching.
- New settings `app_update_repository` and `app_version`: the people using the app get one Windows
  notification per newer GitHub release (checked at most once a day on a background thread; state in
  `tmp/app_update_check.json`). `pyapp_api.notify(open_path=...)` accepts `https://` addresses.
- New setting `traceback_link_editor` (`"vscode"`, `"cursor"`, `"pycharm"` or `""`): in Windows Terminal
  each frame's `path:line` in a crash report is a link that opens the line in that editor.
- `code/pyapp/fallback_start/README.md` explains the two direct-start scripts.
- `developer_settings.py`: niche settings moved from MEDIUM to ADVANCED (main_environment, working
  folder, stop timeout, crash cleanup script, wrapping, opening logs after the end, sound files,
  issue_log_lines, notification texts, batch shortcuts, log prefixes and relative-path switches,
  error report settings). Names and values are unchanged.
- Browser terminal toolbar: new order (search, wrap, save, clear; settings, logs, crash logs, code;
  info, options, bookmark), and `BUTTONS` now sets the order too. The Logs button opens the log
  folder with this run's log selected (`ui.request(log_file=...)`, sent by the launcher).
- `.vscode/settings.json`: comments for the remaining settings.
- PyInstaller builds no longer pass `--clean`, so its DLL analysis cache speeds up rebuilds.
  `compilation/README.md`: new sections on repeated builds and on prints, crashes and
  `faulthandler` in compiled programs.

### 2026-12-02

- New compilation presets `release-gui` (`release` without a console) and `pyinstaller-gui`
  (a PyInstaller folder without a console).
- New `pyapp_api.reset_window_placement()`: forget the remembered window position, so the next
  start opens the window at its default place; the current run's position is not saved.
- A notification registers its app ID with Windows itself when Setup has not (a copied or moved
  folder, another PC), and records it so `remove-shortcuts` removes it; before, Windows dropped such
  toasts silently.
- README overview diagram names the browser shortcut's `B\B.bat` too; the project README's call
  chain moved here, its "What you can delete" to `code/pyapp/README.md`.
- New dev tool `update-launcher [--check] [--zip PATH] [--allow-major]`: downloads the newest
  release (or reads a `.zip`), shows the versions, changelog, new and removed settings and changed
  files, asks, then swaps `DONT_CHANGE` in a new window once the tool's window has closed
  (`scripts/standalone/launcher_swap.py`). Refuses major versions without `--allow-major`; the
  previous version stays in `generated/backups`. `check_for_update()` and the update check
  also return the release's `zip` address.
- `check_repository.bat` no longer reports pins hidden with `ignore_local_environment_pins.bat` as
  exceptions without effect.
- The interpreter test of `test_app_environment.py` also passes when the tests run from a venv's Python.
- Tests pass on Python 3.8 and 3.15: the layered-window alpha is read unsigned, and the
  access-violation tests no longer use `faulthandler._read_null()`, which 3.15 removed.
- `check_all.bat` is the maximal test: after the pre-push steps it runs the `slow` test group,
  `test_all_pythons` and `fresh_clone_test` (`--quick` skips them). The pre-push hook still runs only
  the fast steps. `release.bat` runs `check_all`, so releases also get the leak, changelog, repository,
  Ruff and Pyrefly checks (`--quick` is passed on).
- `pyapp_tools` batches are sorted into folders: `checks` (groups `check_all`, `check_quick`,
  `check_static`, `check_slow`, `check_compile`; `checks/single` for each check; `checks/tests` for the
  launcher test groups, formerly `tests/run_*_tests.cmd`), `inspect` (startup time, longest paths,
  splash preview) and `maintain` (release, import map, Git hooks, local pins). `check_all.py` takes the
  group as an argument (`--quick` still works).
- New checks in the full run: `test_browser_page` (the page tests with Node.js, which must be installed),
  the app's own tests, and `test_compilation_presets` (a Nuitka build and start of every preset).
- New `check_path_lengths` (in the full run): every path, also `.venv` and the files that appear
  later (bytecode, logs, run folders, `update-launcher`'s download and backup, every preset's build),
  fails when one is too long for Windows or the project folder path could grow by fewer than 40
  characters. `get_longest_paths.bat` uses it to list paths; `get_longest_paths.ps1` is gone.
- `update-launcher` unpacks only `DONT_CHANGE` (not the archive's folders above it) into
  `generated/update` and keeps backups as `generated/backups/<yymmddhhmmss>`. The backed-up version
  is recorded in its `pyapp_settings.py`.
- PyInstaller as a second compiler: a preset (or settings.json) chooses `"backend": "pyinstaller"`.
  The structured settings map to PyInstaller's options, its build tool is installed temporarily like
  Nuitka, and new presets `pyinstaller` and `pyinstaller-onefile-gui` build in seconds without a C
  compiler. Linux builds stay Nuitka.
- The `release` compilation preset uses `--lto=auto` instead of `--lto=yes`: with the Zig compiler
  Nuitka downloads when Visual Studio is missing, forced LTO failed to link.

### 2026-12-01

- Add `ignore_local_environment_pins.bat [--off]` to hide untracked Python and uv pins locally in the
  template checkout. Other clones can still commit their own pins.

- Developer Tools can check the app with Ruff, Pyrefly or both. Each run can select Ruff rules
  and the Pyrefly preset. The checks use the app's folder exclusions and saved files.

- Set `app_check_exclude_folders` to skip repository-relative folders in Ruff and Pyrefly for
  both the local app hooks and the GitHub app-check workflow.

- Set `github_actions = ["checks"]` to generate a GitHub Actions workflow for Ruff lint, Ruff
  format and Pyrefly on app code. The `PyApp app checks` job can be required for merging into
  `main` and runs for its pull requests, pushes and merge queue.

- Opt in to Ruff lint, Ruff formatting and Pyrefly app checks with `pyapp.checkAppOnMain`.
  Set `pyapp.appCheckTiming` to `pre-commit` (default), `pre-push` or `both`. Pre-commit checks
  staged files on local `main`. Pre-push checks the commit sent to remote `main` from any branch.
  Disable Ruff with `pyapp.checkAppRuff` or select the Pyrefly preset (including `off`) with `pyapp.appPyreflyPreset`.

- New `pyapp_api.report_issue(kind, *, title, description, include_log, attach, extra)`: a prefilled problem report (`"bug"`), feature request (`"feature"`) or `"either"` on `issue_repository`, with system lines and the app's last printed lines cleaned of secrets and personal data (`scripts/standalone/leak_patterns.py`, now shared with the leak check); the full report goes to the clipboard or a file shown in Explorer. New setting `issue_log_lines` (default 300): the last printed lines kept in memory only, also with logs off, at most 1000 characters each. New form `.github/ISSUE_TEMPLATE/feedback.yml`; jump list entries `"report_problem"` and `"request_feature"` (default, left out without a repository). The clipboard code moved to `scripts/standalone/clipboard.py`.
- Replace `crash_report_issue_url` with `issue_repository`: `""` finds the GitHub repository in the project's git remote `origin` (an app that kept the template's remote does not report to the template), `"you/your-app"` names it, an `https://` address is any other issue form. GitHub issues open the new forms in `.github/ISSUE_TEMPLATE` (`bug.yml` with the report in its `log` field, `feature.yml`). Existing `crash_report_issue_url` values are no longer read.
- Taskbar grouping: every window of the app, also those of child processes, gets the starting shortcut's AppUserModelID and its relaunch command, icon and name, so it groups with the pinned shortcut and "Pin to taskbar" pins the shortcut instead of python.exe (`com_tools.set_window_strings`, also used for the console window now).
- New setting `taskbar_jump_list` (default settings, logs, crash logs, stop): Setup writes these shortcuts into the right-click menu of every start shortcut's taskbar button (`scripts/standalone/jump_list.py`).
- New setting `restart_after_crash` (default `0`): after a crash of the app, start it again the same way, up to that many times in a row per start by hand; the report shows for 3 s and the log notes the restart. Not after Ctrl+C, Stop, a missing package, a launcher error or a handled `after_interpreter_crash_script`.
- New setting `close_app_window_to_tray` (default `False`) and `pyapp_api.close_to_tray()`: the X of the app's own window hides it into the system tray (any framework, by replacing the window procedure in the app's process); the tray's Stop and the Stop shortcut still end the app.
- `taskbar_jump_list` gains `"start_modes"` (default, first): each start button's jump list offers the other enabled ways to start the app, never its own.
- New `pyapp_api.confirm_close(question)` (ask before the app's window closes with its X; `None` stops asking; Stop never asks) and `pyapp_api.close_behavior()` (the current question, close-to-tray state and `confirm_on_close`); close-to-tray and the question share one window hook.
- Notifications without Start Menu shortcuts: Setup registers the app's AppUserModelIDs with name and icon under `HKCU\Software\Classes\AppUserModelId` (recorded in `generated/registered_app_ids.json`, stale ones removed; `remove-shortcuts` removes them). Windows dropped toasts for unregistered IDs silently.
- Jump list entries `"separator"` (never first, last or doubled) and `"project_folder"` (Explorer); the default list is `start_modes`, a separator, settings, logs, crash logs, project folder, stop.
- New `pyapp_api.on_close(callback)` (the callback decides whether the X may close the window; it runs before `confirm_close`'s question) and `pyapp_api.instance_count()`.
- New setting `notify_when_hidden_in_tray` (default `True`) and `notify` parameter of `pyapp_api.minimize_to_tray()` / `close_to_tray()`: hide into the tray without the explaining notification.
- `pyapp_api.notify(..., via="tray")`: a notification from a temporary tray icon (`system_tray.show_balloon`), instant and without registration, gone with the icon; `via="toast"` (default) stays in the notification center. The docstring explains when to use which.
- `pyapp_api.on_stop` callbacks also run when Windows signs out or shuts down: a hidden window of the app's process answers `WM_ENDSESSION` (works with and without a GUI), the console handler takes the logoff/shutdown events, and Windows shows the app as saving while they run.
- New `pyapp_api.open_log()` (log folder with this run's log selected) and `open_crash_logs()` (crash log folder, created if missing), like the Logs and Crash-Logs shortcuts.
- New `pyapp_api.check_for_update(repository, current_version)`: the newest GitHub release if newer, else None (`update_check.fetch_latest` takes the repository now).
- The startup benchmark measures classic console, Windows Terminal, browser, and no-terminal launches against direct Python. The configured terminal shortcut remains selectable with `--targets terminal`.
- The launcher and watchdog defer traceback reporting and raw-output recovery imports until an error needs them, reducing warm startup overhead.
- Fewer standard-library imports on every start: `shutil` (and with it the bz2/lzma/zstd modules), `platform`, `tempfile`, `secrets`, `unicodedata` and `uuid` are imported only where they are used; random file and folder names come from `os.urandom`.
- Faster no-terminal starts (about 0.1 s here): `start_program.py` starts the hidden watchdog before its own imports, settings check and environment check, and releases it through the run folder's `launch.json` (go with the final environment changes, or cancel). The watchdog also ends when the launcher ends without deciding. Terminal and browser starts are unchanged, so no window appears for a start that then fails.
- Faster app start in every mode (about 25 ms with a terminal, 80 ms without here): the watchdog starts the venv's base `python.exe` itself with `__PYVENV_LAUNCHER__` instead of going through the venv's redirecting `python.exe` (`bg_watchdog.venv_interpreter`; only for a CPython venv of the launcher's own Python). The app sees the same `sys.executable`, `sys.prefix` and `sys.path`; the app's process is now the Python itself, without the redirector in between. `pyapp_api` no longer imports `subprocess` and `uuid` at startup.
- Faster browser terminal starts (about 0.5 s here): the page opens through the shell's default browser directly (`os.startfile`, webbrowser's first choice on Windows) instead of through `webbrowser`, whose import and search for browsers on PATH took about 0.3 s; `browser_host.py` binds the port and opens the page before it loads the package (`browser_terminal/opener.py`, `host.run(..., listener)`); and the watchdog starts while the page loads, waiting until the console has the page's size before it writes anything (new package setting `ready_env_var`, `PYAPP_BROWSER_CONSOLE_READY`).
- The launcher's start window (and the splash, after its minimum time) closes up to 50 ms sooner: the startup acknowledgement is checked every 10 ms instead of every 50 ms (watchdog: 20 ms).

### 2026-11-30

- Show the ASCII-art program name also at the start of an app with a terminal (classic console, Windows Terminal, browser), never twice in the same window. New setting `show_program_name_banner` (default `True`) turns it off everywhere.
- Rename settings: `print_prepend`, `input_prepend`, `log_print_prepend`, `log_input_prepend` -> `print_prefix`, `input_prefix`, `log_print_prefix`, `log_input_prefix`; `terminal_alpha` -> `terminal_opacity`; `start_in_shortcut_position` -> `use_shortcut_start_folder`; `start_on_windows_start` -> `start_with_windows`; `args_for_main_py`, `environment_for_main_py` -> `main_args`, `main_environment`; `foreground_after_success`, `foreground_after_failure`, `foreground_on_first_print` -> `bring_to_front_after_success`, `bring_to_front_after_failure`, `bring_to_front_on_first_print`; `flash_on_success`, `flash_on_failure` -> `taskbar_flash_on_success`, `taskbar_flash_on_failure`; `stop_running_shortcut_name` -> `stop_shortcut_name`; `error_date_format` -> `crash_report_date_format`; `tab_bar_color` -> `windows_terminal_tab_color`; `uv_user_python_visible_globally` -> `register_python_globally`. The old names are no longer read: rename them in existing `developer_settings.py` files, or their values are ignored and the defaults are used. `data/protected_baseline.json` regenerated for the unreleased 0.0.1.
- The app's own windows, for any GUI framework (`scripts/desktop/app_window_settings.py`): new settings `set_app_window_icon` and `set_app_window_title` (default `True`) replace a framework's default icon (Tk's feather, the Python icon, none) with `icon.ico` and a default title (`tk`, `python`, none) with `program_name`; an icon or title the app sets itself is kept. `remember_app_window_placement` (default `True`) reopens the first window where, and as large as, it was last closed (per PC, `generated/app_window_placement.json`; never off-screen). `app_window_title_bar` (default `"dark"`; `"light"`, `"windows"` follows Windows' app mode, `""` leaves it) sets the title bar color. Without a terminal, `start_minimized` / `start_maximized` act on the app's first window and `have_running_animation_in_taskbar` on each of its windows. The example `main.py` no longer sets its title and icon.
- Move rarely needed developer settings (native window controls, close confirmation, completion titles, taskbar indicators) into a new ADVANCED section at the end of `developer_settings.py` and `data/dev_settings_default.py`. Setting names and values are unchanged.
- Split `browser_terminal/host.py` into `pseudoconsole.py` (Windows API, ConPTY, window helpers), `web_server.py` (HTTP and WebSocket) and `terminal_session.py` (session, page messages, UI requests, opening files). `host.run`, `host.main`, `host.complete_config` and the `host.report_ignored` hook behave as before.
- Replace the duplicated Git command handling in `pyapp_tools/src` with `_git.output` (exit codes that count, empty result or explained error on failure, optional readable paths).
- Add the `slow` test group (`test_dev_tools_real_uv.py`, `run_slow_tests.cmd`): add, sync, upgrade, remove, clear-packages and change-python against the real uv and PyPI in a copy of the project. It runs only with `PYAPP_SLOW_TESTS=1`, which `run_slow_tests.cmd` sets.
- Replace the weekly workflow with a monthly one (`pyapp-template-monthly.yml`, the 1st of each month): the tests on Python 3.8 and the newest Python, and the fresh-clone check. The keepalive job is gone, so GitHub pauses the schedule after 60 days without repository activity.
- Test `make-self-contained` itself (declining, copying uv, rebuilding or syncing the environment, a Python outside the folder), not only its status. Hook and push-message tests check the key facts instead of whole sentences.

### 2026-11-24

- Shorten the browser host and Windows notification module paths. Keep the protected fallback path and stop predicting or generating its bytecode in the path scanner and fallback tests.

### 2026-11-16

- Rename the developer menu launcher to Open Developer Tools Menu.cmd and update documentation links and repository fixtures.

- Move Linux compilation launchers, settings and guide into dev_tools/compilation/linux; update backend lookup and relative launcher/documentation paths.

- Add WSL Linux compilation/setup developer commands, separate Linux settings, disposable Linux Python/app/Nuitka environments, Linux-native build storage, archived executable permissions and diagnostic reports. Keep Windows environments and launcher services separate.

- Automatically provide Nuitka and its helpers in a disposable build-package directory, constrained to installed app dependency versions. Preserve the managed environment and lock file, reuse already installed build packages, and remove temporary installations on success/failure/Ctrl+C. Keep dry runs and syntax-only checks installation-free.
- Organize developer launchers into packages, python, project and compilation subfolders; fix relative backend paths and update guides/callers. Remove duplicate root compilation launchers and the empty obsolete settings file/redirect guide. Preserve protected backend commands and legacy configuration reading for existing projects.
- Group compilation under a developer-tools submenu and dedicated editable folder. Add development, standalone, onefile and GUI presets; structured jobs, buffering, plugin/package/data inclusion settings; CLI overrides; separate preset output directories; and validation before environment preparation. Preserve existing commands and legacy extra arguments, and document compilation stages, recommended choices and launcher/runtime limits.

### 2026-11-15

- Stabilize the native tray regression by sending acknowledged conhost caption system commands and observing restored/maximized states before the next transition. Keep delayed tray callbacks and all minimize, placement, notification and cleanup assertions; launcher runtime behavior is unchanged.
- Add managed maximize-on-start and independent idle-sleep/display protection (off by default); release power requests at app completion and re-enable blocked conhost Close before reporting. Foreground/instance-focus restores tray-hidden windows. Add matching optional argument-friendly batch entry points, guarded one-attempt recovery with a final "crashed" argument, and additional native arithmetic/in-page crash statuses. Browser gains remembered live print/input prefix toggles, configurable toolbar visibility and a labeled activity/outcome indicator that survives reconnect and watchdog exit. Add managed-Python syntax validation and explicit Nuitka terminal/no-terminal standalone/onefile build and cleanup tools, with no automatic compiler installation. Extend supported-terminal/CI ANSI presentation and document runtime/host/compilation limits with regressions.
- Fix intermittent topmost regression failures by exercising a visible, off-screen, nonactivating tool window instead of a hidden window. Retain every native style assertion, remove the ineffective polling delay, and check topmost state on the real conhost probe too.
- Add explicit working_directory for managed/fallback starts, Ctrl+C interrupt/ignore/confirmation policies with Stop bypass, an optional noninteractive recovery script after recognized interpreter crashes, and a per-user Windows Startup shortcut applied/removed by Setup. Document scope, recovery logs/context, logging/buffering tradeoffs and measured import-only startup observations; cover paths, signal policies, crash gating and owned Startup shortcuts in regressions.
- Make validation less disruptive without skipping checks: hide captured-output worker/Git/WPF/verifier consoles and preserve diagnostics explicitly. Keep the native API probe hidden by default, with an opt-in visible mode for manual inspection. Retain the real tray window lifecycle checks because hiding/isolating their target changes Windows behavior. Wait briefly for the actual topmost flag under load while retaining its assertion.
- Add wrap_terminal_output=True with native conhost/WT console-mode control and a remembered live browser Wrap lines switch. Native no-wrap can overwrite the rightmost cell; browser no-wrap uses horizontal scrolling up to the existing 1,000-column host limit. Preserve other console flags and full log text; cover validation, native mode toggles, browser defaults, saved preferences and resizing.
- Use the app name and large app icon in minimize-to-tray notification titles; discard notices that cannot be displayed immediately instead of queueing stale instructions. Intercept balloon delivery in native regression probes while checking payloads/counts and retaining real tray/window lifecycle coverage, so validation no longer floods Windows notifications.
- Fix a race in the native conhost tray regression: acknowledge simulated Shell callbacks before starting the next minimize cycle instead of relying on a 50 ms sleep. Exercise delayed callbacks, retain all lifecycle assertions, and include window/controller state in timeout diagnostics.
- Move TODO, window lifecycle rules and the release checklist into docs; rename data/docs to data/readme_resources and update links. Keep documentation-only TODO edits exempt from the main-branch changelog gate.

- Run every Git-hook check against an isolated submitted checkout: commit checks use the index (including temporary path-only commit indexes); push checks use each distinct submitted commit's code, configuration and files. Preserve source refs for history checks, checkout line endings and local work/index; add real disposable Git regressions.
- Add docs/RELEASE_CHECKLIST.md and document window lifecycle transitions in docs/WINDOW_LIFECYCLE.md, linked from the launcher README. Cover placement/maximized restoration, duplicate restore, simulated Explorer recovery, quiet shutdown and completion close/recovery/foreground combinations. Finish taskbar activity for hidden terminals and use the owned dedicated WT window for foreground restoration.
- Make template-settings equality snapshot-aware: pre-commit compares staged developer/fallback files; pre-push regression checks compare both files at each pushed commit tip, including non-HEAD branches and multiple refs. Ordinary/manual test runs still compare working files. Preserve local preferences, compare values/comments, and fail closed on missing Git blobs or malformed refs; add disposable Git and real-hook regressions.
- Remove the system tray icon when its terminal is restored (including external foreground requests), and recreate it only on the next minimize. Explorer restart restores access without leaving an icon for a visible window; cover repeated cycles and native icon removal in regressions.
- Add replace_minimize_with_minimize_to_system_tray (off by default) for conhost/dedicated WT windows. Hide only after a recovery icon exists; request an explanatory Windows tray notification on every minimize, restore on icon/notification click, and offer per-run Stop with the existing timeout. Preserve access on notification/controller failures and Explorer restart; remove the icon during watchdog cleanup, including completion/recovery paths.
- Use terminal_alpha=None for host-default opacity. Reorder developer/fallback settings by launch, host/window, completion, taskbar, notifications, shortcuts/logs, appearance and installation; keep bootstrap literals unchanged. Evaluate completion titles and static notification text as f-strings in settings, preserve literal braces in consumers and replace only exit-time notification fields in one pass.
- Add optional native taskbar running activity, independent green/red success/failure highlights and attention flashing. Add configurable Windows completion notifications with plain-text title/body templates, disabled-delivery diagnostics and no optional Python dependencies. Move completion titles/WAV paths to developer settings, add classic-console allow_minimize/allow_maximize, and put backend behavior after version while keeping the empty-argument launch marker with launcher constants.
- Add terminal_alpha and always_on_top for native terminals, classic-console minimize/maximize caption controls, and confirm_on_close with explicit host capabilities: close everywhere, block for conhost, prompt/hide for browser tabs. Use a dedicated WT window for window-wide options; reject unsupported close modes before starting and preserve existing defaults.
- Always include the code folder on the application's import path for normal and fallback starts, retaining main-script-folder precedence so nested entry scripts can import shared root modules and code/settings.py.
- Print the actual unique crash-log filename immediately below the traceback after a successful write; make it clickable through Windows Terminal hyperlinks and browser-terminal file links, with plain paths elsewhere.
- Let Linux fallback users choose a Python executable or versioned command with python_command at the top of the shell file; default to system Python on PATH and remove automatic generated-environment probing. Keep explicit selections strict, paths quoted and dependencies user-managed.
- Make missing-file diagnostics actionable: name the path setting, offer correcting it or restoring the file, explain optional-file disablement and remind users to regenerate shortcuts after path changes.
- Send explicit browser-terminal titles and embedded status icons, including on automatic close, so completion appearance survives server shutdown. Add completion regressions, a settings-print button to the Tkinter example, settings-path/import guidance and rendered traceback images in the README.
- Leave generated shortcuts' Start in empty and rename the working-folder setting to start_in_shortcut_position: True keeps the Windows-supplied starting folder; False selects the main script's folder. Preserve explicit working-directory overrides and accept the legacy setting name for existing projects; document Setup regeneration and inherited-folder semantics.
- Protect the pyapp source tree from parent ignore patterns, re-exclude local caches/environments and allow only four portable generated files. Preserve nested temporary/release exclusions and test broad parent patterns, runtime artifacts and the excluded-ancestor limitation using real disposable Git repositories.
- Use a bold cyan fallback-start heading instead of a yellow background for better terminal readability.
- Add Start without launcher --LINUX.sh, preferring a working Linux .venv and falling back to Python 3.8+ on PATH. Reuse the standalone fallback helper with portable configured paths, Linux diagnostics and no Windows-icon injection or terminal pause; enforce LF for shell files and cover native Linux selection/argument/error behavior.
- Capture bounded, unredacted local/global variable representations in application traceback reports, including chains/groups and captured thread/shutdown errors. Add v to the close/recovery prompts to append the snapshot to the crash log (or export a separate system-temp text file) and open it; keep original tracebacks, automatic-close behavior and reports without frames intact.
- Add independent foreground_after_success=False and foreground_after_failure=True settings. Ctrl+C never requests completion foreground attention. Restore/focus classic-console or browser completion windows only when kept open, after other completion actions, preserving automatic-close behavior and reports if focus is denied.
- Make Git-hook headlines actionable from their first line: translate common test and repository failures into repairs, summarize multiple failures, name formatting/lint fixes and compatibility registrations, prioritize secret findings and explain commit-history repairs, and add clear context when a hook tool cannot run. Keep full diagnostics and file links below the headline.
- Fix CRLF endings in the new package-tool command files and register/document test_app_environment.py in the app test group and test-file table.
- Add foreground_on_first_print (off by default) for one-time classic-console/browser focus on the app's first stdout/stderr output, including imported modules. Keep hidden starts and pseudoconsole message windows hidden; attention failures cannot interrupt printing.
- Expose completion/button icon paths, rendered success/failure titles, resolved user settings/log/crash-log paths, project root and original start folder to the application through environment variables. Disabled paths are empty and path export creates no folders; launcher version is not exported.
- Register install-requirements and reset-imports as protected Developer Tools commands; report missing command registrations by name instead of dumping assertion lists into Git popups, and clarify the repair instructions.
- Install the highest matching stable uv release for uv_version ranges, checking all release-list pages and Windows archive/checksum availability instead of downloading latest and rejecting it. Keep exact-pin, unrestricted and matching-bootstrap download paths; preserve installed uv on lookup failure.
- Add Developer Tools commands to reset package declarations to reviewed imports (keeping retained constraints and requirements_path packages) and import a requirements file with uv add -r; provide standalone .cmd launchers and regression coverage.
- Capture errors from application `atexit` callbacks registered on Python 3.8/3.9, preserving native shutdown order, callback arguments, decorator returns and equality-based unregistration. Document the workaround's pre-setup registration limit.
- Clarify other Git-hook headlines: name failing launcher tests/checkers, explain compatibility and missing changelog failures, distinguish staged leaks from leaks in pushed commits, and give a Setup action when Python is missing.
- State explicitly in the blocked-push headline that developer settings do not match the fallback developer settings, using short filenames; keep full paths in the detailed diff.
- Add working folder, settings paths, crash-log folder, and the actual per-run log file to browser run info. Supply launcher metadata through a generic info-update API so the browser-terminal package remains reusable.
- Show the browser-terminal package folder in the browser run-info panel.
- Use `</>` for the browser code button and document symbols for logs and crash logs; add a crash-log folder button when its shortcut is enabled.
- Move notification options into their own section of the browser gear menu and remove the separate bell button.
- Add an OK button to dismiss the browser bookmark panel and return focus to the terminal.
- Clip browser-terminal selection highlights to each line's text and keep an arrow pointer over the terminal, with a hand for links.
- Browser terminal: zoom in steps of about 15 % (Ctrl+/-, Ctrl+wheel) and smoothly with a touchpad pinch, redrawn at most once per frame; files and folders opened from the page, and the page after clicking one of its notifications, come to the front.
- The raw output is written to the run folder in `tmp\runs` while the app runs; only after a failure with output is it moved next to the log as `.output.log`.
- Browser terminal: new `settings.py` with the defaults of every terminal (font, cursor, colors, zoom, scrolling, the gear menu's switches, notifications, bringing opened windows to the front).
- Enlarge the browser toolbar icons and buttons. Batch fractional touchpad scrolling once per frame, pause following while reading scrollback, and prevent pending output writes from overriding touchpad movements.

### 2026-??-?? - initial release

