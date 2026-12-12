# Launcher development tools

Tools for working on the launcher in `code/pyapp/DONT_CHANGE`: checks, measurements, releases
and the template's own Git hooks. Apps use only a few of them through the launcher: the dev tools
`check-ruff` / `check-pyrefly` (`src/check_app.py`), the app Git hooks of the `git_hooks` setting
(`src/run_app_hooks.py`, `src/check_git_leaks.py`, `src/check_staged_ruff.py`) and the `"leaks"`
and `"checks"` GitHub Actions. Without those, the folder can be deleted.

The `.bat` files are sorted into `checks`, `inspect`, `maintain` and `tests`. Double-click one, or run it
from a terminal with arguments. Each one uses the Python the launcher has already set up. When it
finishes, press Enter to run it again with the same arguments, or close the window. The `.bat`
files pass their arguments to the underlying tool. The terminal title shows the filename you launched,
including when an alias forwards to another batch.

- [`checks`: tests and checks](#checks-tests-and-checks)
- [`inspect`: measurements and previews](#inspect-measurements-and-previews)
- [`maintain`: releases, data and Git settings](#maintain-releases-data-and-git-settings)
- [The template's Git hooks](#the-templates-git-hooks)
- [Optional app checks on main](#optional-app-checks-on-main)
- [GitHub Actions](#github-actions)

## `checks`: tests and checks

Groups first; `single` holds each check on its own. The launcher's regression tests themselves
are in [`tests/`](tests/README.md): `tests/run_all.bat [groups or files]` runs all of them or the
groups and files you name, `tests/run_<group>.bat` one group (`app`, `setup`, `browser`, `git`,
`tools`, `files`, `slow`; `slow` sets `PYAPP_SLOW_TESTS=1`).

| Batch | What it runs |
| --- | --- |
| `checks/check_all.bat` | **The maximal test**, with a summary: the leak check over the commits this branch has that its remote does not, the changelog check (`src/check_changelog.py`: for `main`, launcher changes need a `CHANGELOG.md` entry), the repository check, `verify_launcher` and the tests (in parallel), then `check_slow` (the `slow` test group, `test_all_pythons`, `test_fresh_clone` with committed files only, the browser page tests and the app's tests) and `check_compile` (a build of every compilation preset). These take a while and need internet; `check_quick.bat` leaves them out. Manual invocation checks working files. The pre-push hook runs only the fast steps, in submitted-commit checkouts, stopping at the first failure. Double-click `link - check_all.cmd` from the `pyapp_tools` folder for the same check. |
| `checks/check_quick.bat` | What the pre-push hook runs: `check_static` and the launcher tests, in parallel (about a minute). |
| `checks/check_static.bat` | No tests: the leak check, the changelog check, the repository check and `verify_launcher` (seconds). |
| `checks/check_all_allow_warnings.bat` | Runs `check_all.bat --allow-warnings`. Pyrefly warnings are shown and allowed. Errors, tool failures and Ruff findings still fail the run. |
| `checks/check_slow.bat` | The `slow` test group, `test_all_pythons`, `test_fresh_clone`, `check_path_lengths` (fails when the project folder path could grow by fewer than 40 characters), `test_browser_page` and the app's own tests in `code/tests` (minutes, internet). |
| `checks/check_compile.bat` | `test_compilation_presets`: a build of every compilation preset (Nuitka or PyInstaller) (minutes per preset). |
| `checks/single/check_git_leaks.bat [--no-history]` | Looks for secrets (token formats, private keys, passwords in code, secret files) and personal data (home folder paths, email addresses, machine files) in the files Git would publish and in every commit. Secrets are masked; exits nonzero if any are found. Put `leak-check: ignore` on a line to accept it. It finds common formats and cannot prove that a repository is clean. |
| `checks/single/check_repository.bat [--max-mb 5] [--why PATH] [--ignored]` | Finds what breaks clones, other PCs or Windows: tracked files that `.gitignore` says to ignore, `!` exceptions in `.gitignore` files that do not take effect, mixed line endings (fix: `git add --renormalize .`), paths that differ only in letter case, names Windows cannot use, paths too long for Windows, large files, tracked caches and environments, nested Git repositories. `--why PATH` shows which `.gitignore` line decides a path (also an exception that keeps it); `--ignored` lists the ignored files and folders by size, i.e. what stays on this PC. Read-only. Secrets are `check_git_leaks.bat`'s job. |
| `checks/single/verify_launcher.bat [--fix] [--allow-warnings]` | Runs Ruff lint (including pathlib `PTH` and security `S` checks), Ruff format and strict Pyrefly on `DONT_CHANGE`, targeting Python 3.8 with its own `ruff.toml` and `pyrefly.toml`. Pyrefly warnings are shown and fail by default. Pass `--allow-warnings` to allow a warnings-only run, including through `check_all.bat`, `check_quick.bat`, and `check_static.bat`. `--fix` applies safe Ruff fixes and formatting first; `--unsafe-fixes` also applies Ruff's unsafe ones. Needs `ruff` and `pyrefly` on PATH, or `uvx`. |
| `checks/single/test_all_pythons.bat [versions] [--pattern]` | Runs the regression tests on Python 3.8, the template's configured Python and the newest stable Python, or on the versions you name. The Pythons are kept in your temporary folder. |
| `checks/single/test_fresh_clone.bat [--timeout] [--keep]` | Clones the current commit into a temporary folder with spaces in its path, runs Setup, starts the launcher without a terminal and runs a dev tool, which finds files missing from Git. Then smoke tests: the log without a terminal (prints and native output), a Python error (crash log), a hard interpreter crash (crash log, last output kept), a start without internet, a start after moving the folder, and Setup updating the shortcuts for the new place. Only committed files are tested, and it lists what isn't committed. `main.py` in the clone is replaced by a probe, and Setup there leaves your Start Menu and Desktop alone. Not covered: a missing package, whose recovery menu waits for an answer. |
| `checks/single/check_path_lengths.bat [count] [--headroom 40] [--report]` | Checks every path against the Windows limit (files 259 characters, folders 247): the existing ones, also ignored ones such as `.venv`, and the ones that appear later: `__pycache__` files, this PC's log and crash log, a run folder, `update-launcher`'s download and backup of `DONT_CHANGE`, and every compilation preset's build (an estimate from the installed packages). Fails when a path is too long or the project folder path could grow by fewer than `--headroom` characters. With a folder argument it scans that folder only. |
| `checks/single/test_browser_page.bat` | Runs the browser terminal page's tests (`browser_terminal/tests/test_web.cjs`) with Node.js. The regression tests skip them without Node.js; here a missing Node.js is a failure. |
| `checks/single/test_compilation_presets.bat [presets] [--keep]` | Builds a small probe with each preset of `compilation/presets.json` (the preset's own options, not `settings.json`) using the app's Python and the preset's compiler (Nuitka or PyInstaller), then starts each program and checks that it ran. Builds use a temporary folder. With `--keep`, builds are saved to `code/pyapp/compilation/output/windows/preset-test`. Nuitka may download a C compiler on the first run. |

## `inspect`: measurements and previews

| Batch | What it does |
| --- | --- |
| `inspect/get_startup_time.bat` | Measures warm startup until the main script runs in a temporary project copy. Defaults to classic console (`conhost`), Windows Terminal (`wt`, skipped if unavailable), `no_terminal`, `browser` (opens the default browser), and `direct` (the `.venv` Python baseline). Use `--targets` to select modes, including `terminal` for the configured terminal shortcut. Other options are `--runs`, `--timeout`, and `--keep`. Also available as `link - get_startup_time.cmd` in `pyapp_tools`. |
| `inspect/get_longest_paths.bat [count] [folder]` | Lists the longest paths, as `check_path_lengths --report`: never fails. Also available as `link - get_longest_paths.cmd` in `pyapp_tools`. |
| `inspect/show_splash_screen.bat [--seconds SECONDS]` | Previews the splash exactly as the next no-terminal start shows it (name, icon, next `splash_screen_messages` line, `app_version`), even when the splash setting is disabled. Stays open until you click it or press Escape; `--seconds` optionally enables automatic closing. Does not start the app or prepare its environment. |

## `maintain`: releases, data and Git settings

| Batch | What it does |
| --- | --- |
| `maintain/release.bat [patch\|minor\|major\|X.Y.Z]` | Checks that a release is possible, runs `check_all` (everything, including the slow checks; `--quick`: `check_all --quick`), sets `LAUNCHER_VERSION`, saves the `PROTECTED_*` lists of `pyapp_settings.py` in `data/protected_baseline.json` (until the next MAJOR version the tests refuse to take an entry off), turns the `## unreleased` changelog section into `## <version> - <date>` and writes a zip of the tracked `DONT_CHANGE` files to `pyapp_tools/maintain/zip_releases` (ignored by Git except its `.gitkeep`). Without a version it only checks. It refuses uncommitted changes unless you pass `--allow-dirty`, and commits nothing. It does not offer to run again. Also available as `link - release.cmd` in `pyapp_tools`. |
| `maintain/update_project_files.bat [--check]` | Makes `data/project_files` (what `Create missing project files.cmd` copies) match the files Git tracks outside `DONT_CHANGE`, without the `.ico` files: adds, replaces and removes files. Run it after changing a file outside `DONT_CHANGE` and commit both together. `--check` only lists the differences (exit code 1), as the `check_all` step "Project files copy" does. Does nothing in an app made from the template. |
| `maintain/regenerate_jump_list_icons.bat` | Rebuilds the bundled jump list ICOs from the dedicated jump list PNGs and shared overlay PNGs using the standard icon renderer. |
| `maintain/make_import_map.bat` | Regenerates `data/import_to_package.txt`, the import name to PyPI project list that `find_imports` uses for packages that aren't installed yet. Needs internet and takes a few minutes; progress is cached in `DONT_CHANGE/tmp`, so an interrupted run continues. Cached projects older than 30 days are read again. Options: `--count` (default 8000), `--workers`, `--output`, `--cache`, `--max-age-days`, `--refresh` (read every project again). |
| `maintain/enable_git_hooks.bat [--off]` | Turns both hooks on (or off) for this clone and for every later clone of the same repository on this PC: it sets `core.hooksPath` here and adds an `includeIf "hasconfig:remote.*.url:<this origin>**"` to your global Git configuration that points to `~/.gitconfig-pyapp-hooks` (Git 2.36+). Clones of other repositories and other PCs are not affected; Setup never changes Git settings, so people who clone the template do not get the hooks. In VS Code, the popup shows the hook's leading summary; full diagnostics are under **Show Command Output** (or View → Output → Git). |
| `maintain/ignore_local_environment_pins.bat [--off]` | Hide untracked `.python-version` and `uv.lock` from Git in this checkout. Writes local rules to the ignored `code/pyapp/generated/.gitignore`. Use `--off` to remove its rules. |

## The template's Git hooks

These are the hooks for working on PyApp-Template itself, turned on with
`maintain/enable_git_hooks.bat`. Apps made from the template get their own, simpler hooks
through the `git_hooks` setting (`../data/git_hooks/`), which Setup turns on.

| File | What it does |
| --- | --- |
| `src/git_hooks/pre-commit` | Stops a commit whose staged changes contain secrets or personal data, so nothing has to be taken out of a commit later, or whose staged launcher files fail Ruff's lint or format check (`src/check_staged_ruff.py`; checks what is staged, not the files on disk), or whose staged template settings differ from staged fallback defaults (`../scripts/settings_defaults.py --staged`), or that would break what existing projects rely on (`src/check_protected.py`: runs `test_template_contract.py` when `code/pyapp` changes; the `PROTECTED_*` lists of `pyapp_settings.py` must match the code and keep every entry until a MAJOR version). Runs all four checks from an isolated checkout of the index, including staged checker code, Ruff configuration, exclusions and compatibility tests. Leaves the original index and working files alone; when everything passes it is silent in editors and shows one `✓` line in a terminal. `git commit --no-verify` skips it once. |
| `src/git_hooks/pre-push` | Stops a push whose commits contain secrets or personal data, including private commit emails: the last check before publishing, also for commits made with `--no-verify`. A push to `main` that changes launcher files without changing `CHANGELOG.md` is stopped too. Runs the complete pipeline, including repository checks, `verify_launcher` and regression tests, in an isolated checkout of each distinct submitted commit tip (including non-HEAD branches). All checker code, configuration and tested files come from that commit; original refs/history remain available for leak and changelog checks. In a terminal each step is listed as it finishes, with its time. Without Ruff or Pyrefly, verification is skipped with a note. Git runs it during a push, not you; `git push --dry-run` tests it and `git push --no-verify` skips it once. |

The code these files run is in `src`.

**Failures** put the cause and the repair in the first output line, before test output or
tracebacks, so Git popups in editors explain the block at once: a failing test or checker, a
compatibility problem, a missing changelog entry, CRLF, README-table or test-group problems, or a
possible leak (staged changes for a commit, the affected commits for a push). Several failed
checks are summarized together. Lint and leak reports keep their exact locations; leak values
stay masked. **Show Command Output** has every affected file, clickable locations and the full
repair steps.

**What they check is what you submit.** `src/git_snapshot.py` exports the index (pre-commit) or
each distinct submitted commit tip (pre-push) into temporary repositories, with the submitted
checker scripts, configuration, attributes and test fixtures; untracked files and unstaged
changes cannot cause or hide failures. Shared read-only objects and mirrored refs keep history
checks working, and the checkout's line-ending policy is kept. Unresolved merges and
symlink/submodule entries fail instead of escaping the isolation. Diagnostics name the submitted
scope and map paths back to your files; the editor may show different content at those lines.
The temporary checkouts are removed afterwards; your index, working files and refs are never
rewritten, and Git's temporary index for path-only commits is honored. Ordinary test runs and a
manual `check_all` check the working files instead.

## Optional app checks on main

For maintainers who also keep an app in a clone with the template's hooks. Enable the Git hooks with `maintain/enable_git_hooks.bat`, then run this from your app repository:

```powershell
git config --local pyapp.checkAppOnMain true
```

Set `pyapp.appCheckTiming` to choose when the app checks run:

| Value | When it checks |
| --- | --- |
| `pre-commit` (default) | On local `main`, checks the staged snapshot. |
| `pre-push` | When the push targets remote `main`, checks the commit being sent. For example, `git push origin dev:main` is checked. |
| `both` | Runs the app checks at both times. |

For example, use `git config --local pyapp.appCheckTiming both` to enable both timings.

The selected hook blocks if an enabled checker reports a failure or cannot run. Ruff lint and
format check `code/` with the app's configuration and exclude the launcher, its `pyapp_api.py`
forwarder, generated files and builds. Pyrefly uses its default preset for app code unless a
submitted `pyrefly.toml` or `[tool.pyrefly]` in `pyproject.toml` defines the project scope and
rules. Put that configuration at the repository root or under `code/`. Its project scope should
cover your app files and exclude the launcher. Pyrefly queries the app environment made by
Setup when available.

Set `app_check_exclude_folders = ["code/vendor", "code/tests/fixtures"]` in
`developer_settings.py` to skip those folders and their contents in both local app hooks and
GitHub Actions. Use paths relative to the repository root. These exclusions add to the checkers'
own exclusions. Pyrefly 1.5 or newer is needed to add folders to a Pyrefly project configuration.

Both checkers are enabled by default when you opt in. Set either preference independently:

| Local Git setting | Values |
| --- | --- |
| `pyapp.checkAppRuff` | `true` (default) or `false`. Controls both Ruff lint and formatting. |
| `pyapp.appPyreflyPreset` | `project` (default), `basic`, `default`, `strict`, `all`, or `off`. An explicit preset overrides the app's preset. Explicit error settings in the app configuration still apply. |

For example, to run only strict Pyrefly:

```powershell
git config --local pyapp.checkAppRuff false
git config --local pyapp.appPyreflyPreset strict
```

Turn off this per-clone switch with `git config --local pyapp.checkAppOnMain false`. Both hooks
run locally. Merges on GitHub use the repository's own checks.

## GitHub Actions

The template's own workflows (`.github/workflows/pyapp-template-launcher-tests.yml` and
`pyapp-template-fresh-clone.yml`) run only for pushes and pull requests to `main`, on purpose: work on
`dev` is checked by the pre-push hook and reaches CI through a pull request into `main`. Their actions
are pinned by release tag, not by commit SHA. Changing a workflow also needs its new digest in
`KNOWN_TEMPLATE_WORKFLOWS` (`scripts/github/template_workflows.py`).

Use the [release checklist](../docs/RELEASE_CHECKLIST.md) to record the candidate commit, automated results,
desktop checks and artifact validation. Desktop state/attention rules are in
[WINDOW_LIFECYCLE.md](../docs/WINDOW_LIFECYCLE.md).
