# code/pyapp

Everything that makes your Python code a Windows app: its settings, the launcher, the
environment it runs in, its icons and tools. Your own code lives one folder up, in `code/`
(`main.py` and your modules); here you mostly edit `developer_settings.py` and `default_settings.py`.

**New here? Follow the [developer checklist](DEVELOPER_CHECKLIST.md) or read the [manual](MANUAL.md).**

- [What is in this folder](#what-is-in-this-folder)
- [developer_settings.py](#developer_settingspy)
- [Settings for different PCs](#settings-for-different-pcs)
- [Developer tools](#developer-tools)
- [The app's tests: code/tests](#the-apps-tests-codetests)
- [icons/](#icons)
- [generated/](#generated)
- [fallback_start/ and Linux](#fallback_start-and-linux)
- [Git](#git)
  - [Screenshots for your README](#screenshots-for-your-readme)
- [What you can delete](#what-you-can-delete)
- [DONT_CHANGE/](#dont_change)

## What is in this folder

| Item | What it is | You | Git |
| --- | --- | --- | --- |
| [developer_settings.py](developer_settings.py) | All settings of the app: name, version, Python, packages, shortcuts, logs, windows | edit | commit |
| [DEVELOPER_SETTINGS_EXPLANATION.md](DEVELOPER_SETTINGS_EXPLANATION.md) | Every setting with its default, to search; Setup keeps it up to date | read | commit |
| [MANUAL.md](MANUAL.md) | How to set up, share and update your app, the settings by topic, and troubleshooting | read | commit |
| [DEVELOPER_CHECKLIST.md](DEVELOPER_CHECKLIST.md) | What to do, from the first start to a release | read | commit |
| `package_files_seen.json` | Your answers when Setup offered the packages of a `requirements.txt`, `pyproject.toml`, ...: not asked again (on any PC) until such a file changes | leave alone | commit |
| [Open Developer Tools Menu.cmd](Open%20Developer%20Tools%20Menu.cmd) | Menu of all developer tools | use | commit |
| [compilation/](compilation/README.md) | Build settings and `Compilation Tools Menu.bat` | edit if you build | commit |
| `compilation/output/` | The builds, made by the compilation tools | leave alone | ignored |
| [icons/](icons/README.md) | The app's icons, all made from `icon.png` | replace `icon.png` | commit |
| [generated/](#generated) | What the launcher creates: the locked packages, the Python version, the environment | leave alone | partly |
| [fallback_start/](fallback_start/README.md) | Starts the app when the launcher itself is broken, or on Linux | use if needed | commit |
| `bugs_and_feature_requests/` | Opens a new problem report or feature request in the browser, for the app (`github_repository`) or for PyApp-Template; bug reports get the versions | use | commit |
| [DONT_CHANGE/](DONT_CHANGE/README.md) | The launcher; replaced as a whole to update it | don't edit | commit |
| `.gitignore` | Keeps the environment, caches and per-PC files out of Git | rarely | commit |

## developer_settings.py

[All settings in one searchable table](DEVELOPER_SETTINGS_EXPLANATION.md)

Start with the Quick start region for the app name, Python, packages and entry point.
Fold regions in VS Code to browse the other topics. Choose **Project > settings-diff**
in Developer Tools or run `code\pyapp\DONT_CHANGE\B\run.bat dev settings-diff` from the
repository root. This compares effective values with the bundled defaults. An app rename
counts once when shortcut names and titles follow it. Arguments, environment variables,
package declarations, package indexes and URL values stay hidden. Each difference includes
the relevant next action, such as running Setup to rebuild shortcuts or `dev sync` to
reconcile packages. The comparison reads settings and performs none of those actions.

The one file to configure the app, read by the launcher at every start; each setting is explained
in a comment above it. Among them:

- `program_name`, `app_version`, `main_script_path` (default `../main.py`), and arguments and
  environment variables for it;
- `python_version`, and `packages` (one requirement per line, like a requirements.txt) or
  `requirements_path`; `package_indexes` for packages from other indexes than PyPI;
- which shortcuts Setup makes and where (`start_menu_shortcuts`, `desktop_shortcuts`, the
  `*_shortcut_name` settings);
- logs and crash logs, and what happens when the program ends (close, stay open, a sound, open the log);
- the window: classic console or Windows Terminal (`use_classic_terminal`), colors, one instance
  or several (`instance_policy`), the startup splash;
- where uv and Python come from (`python_source`, `uv_*`);
- GitHub and Git: the Actions an app can switch on (`github_actions`), the Git hooks (`git_hooks`),
  update notices for the people using the app (`check_for_app_updates`).

A mistake in the file is reported with its line at the next start. A setting missing in an older
file gets its default from `DONT_CHANGE/data/developer_settings_default.py`.

**Startup splash.** `show_splash_screen_for_no_terminal_start = True` (the default) shows a card
with the app's name, `app_version` and `icons/icon.png` while a no-terminal start prepares the
environment. `splash_screen_messages` lists lines for under the name; each start shows the next
one. The card closes when the launcher starts `main.py`, stays at least 0.5 seconds without
delaying the app, and does not wait for the app's GUI. Minimized starts skip it, and it needs no
packages. Limits: [startup splash details](DONT_CHANGE/docs/RUNTIME_SETTINGS.md#startup-splash).

## Settings for different PCs

The defaults fit your own PC and most others. Change these only if the app has to run from its own folder or on a PC
managed by a company:

| Setting | Default | Portable folder | Managed PC, downloads allowed | Managed PC, downloads blocked |
| --- | --- | --- | --- | --- |
| `uv_prefer` | `"global"` | `"local"` | default | default |
| `uv_install_if_missing` | `"global"` | `"local"` | default | `"never"` |
| `python_source` | `"uv_user"` | `"local"` | default | `"system"` |
| `register_python_globally` | `True` | default (not used) | `False` to leave PATH alone | default (not used) |
| `use_system_certificates` | `False` | default | `True` if downloads fail with a certificate error | the same |
| `package_indexes` | `[]` | default | the company's index, if there is one | the company's index |

- **Portable folder:** don't edit the settings by hand. `make-self-contained` sets the first three and also copies uv,
  Python and the packages into the folder. `undo-self-contained` is the way back.
- **Downloads blocked:** uv and Python must already be on the PC. Many companies allow `winget install --id astral-sh.uv`
  and offer Python in their software portal. Packages still need an index the PC can reach. Without one, use a portable
  folder.
- **Proxy:** set the Windows environment variable `HTTPS_PROXY` if your company uses one.
- **Programs blocked:** the app's Python environment is inside the project folder, so a Python from your company alone
  does not help. Ask IT in which folder programs may run, and put a copy made with `make-self-contained` there.
- **PowerShell restricted:** the app works. Making icons and Windows notifications need PowerShell: run
  `regenerate icons.cmd` on another PC and copy the `.ico` files.

## Versioned user state

Set `user_data_folder` in `developer_settings.py` to choose where installed app data lives.
The default is `{documents}/{program_name}`. PyApp resolves `{documents}` to the current
user's Documents folder, including locations redirected to OneDrive or a network drive.
`{program_name}` uses a filename-safe version of the app name. Relative paths start in
Documents, and an empty string also selects the default. Compiled apps resolve the setting
on the end user's machine. Installed runs share this folder across releases.

| `user_state_mode` | How the app selects where to store its data |
| --- | --- |
| `prompt_installed` (default) | Use installed storage. Ask which location to use for this run when the two copies of a settings file or profile differ. Use portable storage for this run if the installed folder cannot be written, for example because of Windows ransomware protection or an offline network drive. |
| `prompt_portable` | Use portable storage, with the same question and the same fallback the other way round. |
| `installed` | Use `user_data_folder` for settings, logs, crash logs and the GUI profile. The app does not start if that folder cannot be written. |
| `portable` | Use `user_settings_path` and the folders `logs` and `crash logs` in the project. GUI state stays in `code/pyapp/generated/app-data/<id>/gui-state.json`. |
| `prefer_installed` | Try installed storage first. Fall back to portable if the settings, GUI profile or enabled log folders cannot be written. |
| `prefer_portable` | Try portable storage first. Fall back to installed if the settings, GUI profile or enabled log folders cannot be written. |

Define defaults as Python assignments in the tracked `code/pyapp/default_settings.py`.
Setup creates the editable `settings.py` if missing, using the existing copy from the other
location when a prompt mode finds only one. Otherwise, the default settings path is seeded
from the shipped defaults. Portable mode defaults to `code/settings.py`. Installed mode puts a
file with the same name in `user_data_folder`. The Settings shortcut opens the selected copy,
and `import settings` loads it in the launched main script and its spawned multiprocessing
workers. Setup and app startup preserve edits
to existing files. When an update of your app adds a setting to `default_settings.py`, `import settings` also has it
for users whose file does not name it, with the default value; their file stays as it is. Lines for settings that the app
no longer uses do no harm. A changed default reaches only new files and files without that setting. Running
`main.py` without the launcher loads only `code/settings.py`. Existing apps without `default_settings.py` can continue using their project
settings file as the source for a new installed copy.

Prompt modes compare settings file contents and GUI profile data. A copy that still equals the shipped
defaults is no conflict. Choosing a location leaves
both copies in place. Setup with redirected input defers a conflict until an interactive start
or until the Settings shortcut is opened. Installed logs use the configured filenames under
`logs/` and `crash logs/`.

On Linux, the default `user_data_folder` is `$XDG_DATA_HOME/<program_name>` or
`~/.local/share/<program_name>`. An existing `~/Documents/<program_name>` stays in use. There is no dialog there: if two
profiles differ, the app uses the one of the preferred location, prints a message and leaves the other unchanged.

The saved GUI state is named `gui-state.json` in both modes. When the new file is missing,
PyApp can copy an earlier installed `gui-profile.json`, portable `state.json`, or installed
`%LOCALAPPDATA%/PyApp/app-data/<id>/state.json` into its place. Set a fixed `user_state_id` before
renaming a released app to keep its portable and legacy profile paths stable. Set the ID to `""`
to disable the GUI profile API. When renaming an installed app, keep using the old folder
by setting `user_data_folder` explicitly. For portable upgrades, carry forward
the settings file and `generated/app-data/`.

Compiled apps use the same installed folder. Portable builds keep settings and logs beside the
outer EXE and the GUI state in `generated/app-data/<id>/gui-state.json`. Compiled apps bundle
license notices. An EXE with a Licenses taskbar entry copies them to the data folder.
`python main.py` uses Python's normal import paths.

`pyapp_api.open_user_state(1, defaults={"units": "mm"})` returns a profile with a `values`
dictionary. Edit it and call `save()`. Increase the schema version only when the data format
changes. Pass `migrations={1: upgrade_from_schema_1}`, where each function accepts a dictionary
and returns the dictionary for the next schema. A migration or replacement preserves the previous
active profile in its `backups/` directory.

PyApp offers to import an existing profile when the selected location has none. When both differ,
choose which settings to save in the active location. Closing a dialog raises
`pyapp_api.UserStateCancelled`. `pyapp_api.user_state_paths()` returns both candidate directories
without creating them. `pyapp_api.open_user_state(mode="prefer_installed")` overrides the run's
storage choice for the profile alone. Pass `choose=` to supply a callback that receives prompt text
and button labels and returns the selected index. `profile.path` gives the actual file location.

Use `profile.values` for JSON-compatible preferences such as units, selected tabs, window
geometry and the last-used capture folder. The profile includes its schema, writer version,
save time and revision. Migrations and replacements save snapshots in `backups/`. Store
camera snapshots and other user files in `pyapp_api.data_folder("snapshots")`, which creates the
folder, follows `user_state_mode` and never asks, or in a folder the user chooses. PyApp keeps the
locks for settings and GUI state in a hidden `.pyapp-locks/` subfolder of each data folder.

If a profile file is unreadable, keep a copy and recover a snapshot from `backups/` before retrying.

### PySide6 window state

The optional [toolkit](DONT_CHANGE/toolkit/README.md) saves and restores the window, tabs and named widgets for
you. Without it, do this:

Give each dock and toolbar a stable, unique `objectName`. Set up the default layout before
restoring it and use `remember_app_window_placement = False` when the app manages geometry.
Then call the following on startup and during a successful close, respectively.

```python
profile = pyapp_api.open_user_state(1)
if profile is not None:
    restored = profile.restore_qt_window(window, layout_version=1)
    # False leaves defaults for any incompatible parts and keeps a backup.

# When the window closes:
if profile is not None:
    profile.save_qt_window(window, layout_version=1)
    profile.save()
```

Qt geometry and dock state are stored separately. Increase `layout_version` when changing
layout compatibility. A failed geometry or dock restore keeps the respective defaults.
The Tk example saves its basic geometry when user state is enabled.

## Developer tools

Double-click [`Open Developer Tools Menu.cmd`](Open%20Developer%20Tools%20Menu.cmd) for the common tools. Choose
**All tools** for the rest, or type a name or a part of it, such as `sync` or `ruff`. Orange tools remove packages or
shortcuts. Or give it a command in a terminal opened in `code/pyapp`:

```bat
"Open Developer Tools Menu.cmd" add requests "numpy>=2"
"Open Developer Tools Menu.cmd" sync
"Open Developer Tools Menu.cmd" change-python 3.13
```

Quote requirements with `<`, `>` or `|`, which the command prompt would otherwise treat as
redirection. Every tool checks `developer_settings.py` first and brings the environment up to
date if needed. Close running app instances before changing packages or Python: Windows locks
the files they use. From another folder, or for scripts and AI agents, the same commands run as
`code\pyapp\DONT_CHANGE\B\run.bat dev <command>`; set `PYAPP_ENTRYPOINT_NO_PAUSE=1` so they do
not wait for Enter at the end.

### Packages

If `requirements_path` selects a [read-only pyproject.toml](#dependencies-from-pyprojecttoml),
edit dependencies there and run `sync`. Package-list edits and import offers are disabled.
Select extras or groups with `dependency_groups`. The editing commands below apply to the
default `packages` block.

| Command | What it does |
| --- | --- |
| `list-packages [--outdated]` | What is installed and why: the main packages with their limit, locked version and how many dependencies each brings in, then every dependency with the packages that need it. Shows local requirements and packages that are missing, at another version or installed by hand (`sync` fixes them), and main packages no file in `code/` imports. `--outdated` also asks PyPI for newer versions. Changes nothing. [Get a monthly GitHub issue](#monthly-issue-with-newer-package-versions) with newer versions. |
| `add [names]` | `uv add`: installs the packages, adds them to `packages` in `developer_settings.py` and updates `generated/uv.lock`. Asks for names when none are given. |
| `remove [names]` | Lists `packages` and removes the chosen ones. |
| `clear-packages` | Lists `packages`, asks, then empties it and syncs (back to 0 packages). The `requirements_path` file is kept. |
| `upgrade [names]` | Upgrades all (or the named) packages within their limits, then syncs. Test the app and commit `uv.lock`. |
| `sync` | Installs the locked project versions, removes temporary packages and restores local requirements. |
| `find-imports` | Scans the code folder offline for imports, maps them to packages and adds the ones you keep checked. Optional imports start unchecked. |
| `reset-imports` | Replaces `packages` with what the code imports, after review. Keeps existing version limits. Static analysis misses plugins and dynamic imports: review removals. |
| `install-requirements [path]` | `uv add -r`: adds the packages of a requirements file to `packages`. For a file that should stay the source of truth, use `requirements_path` instead. |
| `package-files` | Reviews packages and app settings from files in the project root and `code/`. Setup offers the same review. Run this tool to revisit dismissed offers. |
| `terminal` | A command prompt with the environment active and uv on PATH. `uv add`/`uv remove` there are copied into `packages` on the next start; `uv pip install` is not recorded. |
| `export` | Writes `pyapp/requirements.txt` (pinned) from `uv.lock` for tools that need that format. |

**Packages from other tools.** When you bring existing code with its own package list,
`package-files` (and Setup) shows the packages `packages` lacks and offers to:

1. add them with the exact versions of a `uv.lock`, `poetry.lock` or `Pipfile.lock` next to the
   file, as tested (offered first when there is one);
2. add them and install the newest allowed versions;
3. install them only, without recording them (the next exact sync removes them);
4. replace `packages`, after a preview of what is added, changed, removed and kept;
5. use a plain requirements file as `requirements_path`, so the launcher reads that file;
6. ask again next time, or not until the files change.

Package indexes in the files (`[[tool.uv.index]]`, `--extra-index-url`, Pipfile `[[source]]`) go
into `package_indexes`. Supported uv git and URL sources become direct references.
On Python 3.11+, simple Poetry and Pipfile HTTPS Git and archive sources preserve extras, revisions, subdirectories and markers.
The preview skips unsupported local sources and optional Poetry entries with a warning.
Resolve conflicting requirements for the same package and marker before importing.
Keep all marker branches of one package together if it comes from `requirements_path`.

**Migrate app settings from pyproject.toml.** Setup identifies the source file by path and shows each
available change to `code/pyapp/developer_settings.py`:

| Source in the TOML | Destination in developer settings |
| --- | --- |
| `requires-python` | `python_version` if no version is configured or the current Python does not meet the requirement |
| `name` | `program_name` if it still uses the template name |
| `version` | `app_version` if it is empty |
| Missing runtime packages in an extra or dependency group | `packages`, reviewed by group |

Each setting has **Copy this setting**, **Ask again next time** and **Don't ask again until this file
changes**. Package import choices are independent. PyApp keeps the source TOML intact, including
the Ruff, Pyrefly and pytest settings. Run `package-files` to review dismissed offers.

#### Monthly issue with newer package versions

Add `"updates-monthly"` to `github_actions` in `developer_settings.py`, run Setup and commit the new
workflow file. GitHub then checks on the first day of each month (UTC) which main packages have newer versions, and
lists them in one issue. It changes no packages.

- The issue is updated every month and closes itself when there is nothing left to do. If you close it, a new one
  opens only for other versions.
- It names your own limit if that excludes a version, such as `<4`. A version that another package does not allow
  yet is listed as "waiting for" that package, but is no reason to open an issue.
- To try it at once, open **Actions → Package updates → Run workflow** on GitHub.
- The check runs on Windows for a few minutes. In a private repository, that uses your GitHub Actions minutes.
- GitHub switches off scheduled workflows in public repositories without activity for 60 days. The
  **Actions** page then offers to switch them on again.
- It does not replace the [security alerts](DEVELOPER_CHECKLIST.md), which come as soon as a
  vulnerability is known.

#### Dependencies from pyproject.toml

The template's `code/pyproject.toml` holds only the settings of Ruff, Pyrefly and pytest. Keep it
that way unless your app is also a pip package: otherwise its version and Python version are
kept in two files.

To use an existing `pyproject.toml` in the project root, edit these values in
[`developer_settings.py`](developer_settings.py). The path is relative to that file.

```python
packages = ""
requirements_path = "../../pyproject.toml"
dependency_groups = []
```

The launcher reads `[project].dependencies`. Set `dependency_groups = ["hardware"]` to
include a group or extra named `hardware` from `[dependency-groups]` or
`[project.optional-dependencies]`. Each name must identify exactly one group or extra.
Use static requirements. Dynamic dependencies and overrides in `[tool.uv.sources]` are
unsupported. Keep Python and index settings in `developer_settings.py`.

After a change, run `sync` and commit the root file and `code/pyapp/generated/uv.lock`.
The launcher leaves your root lock file alone. To manage packages in the developer tools
again, clear `requirements_path`, reset `dependency_groups` to `[]` and fill in `packages`.

#### Packages for one PC

For a dependency such as a camera driver that only one PC needs, call
`pyapp_api.install_packages("pypylon", scope="local")` from a launched app. In a GUI,
run the call on a worker thread. It returns `False` on failure or without the launcher.

The launcher remembers local requirements in `generated/local_packages.json` and restores
them after a sync or environment rebuild. Preserve that file when updating the app.
For a local wheel, keep the file at the recorded path. Use `status` to see the saved
requirements and `list-packages` to check installed versions.

To forget a local requirement, call `pyapp_api.remove_packages("pypylon", scope="local")`.
Close the app and run `sync` to remove packages that nothing else needs. For a one-time
install that expires at the next exact sync, choose `scope="temporary"`.

### Python, checks and the project

| Command | What it does |
| --- | --- |
| `change-python [version]` | Sets a new `python_version` and migrates: keep package versions, upgrade them, start with no packages, or undo. Before a switch to PyPy it lists the packages without a PyPy wheel and asks. |
| `update-python` | Installs the newest patch release of the project's Python (with a loose `python_version` also a newer minor version) and rebuilds the environment if needed. |
| `compilation` | Opens the compilation menu: `.exe` builds, and Linux builds in WSL; see [compilation/](compilation/README.md). |
| `check-ruff [--ruff-level LEVEL]` | Checks the app's lint and formatting. |
| `check-pyrefly [--pyrefly-preset PRESET] [--fail-on-warnings]` | Type-checks the app with its Python environment. Warnings are shown and the check passes if there are no errors. Use `--fail-on-warnings` to block on warnings too. |
| `check-ruff-pyrefly [...]` | Runs both checks with the same Pyrefly warning policy. Ruff findings still fail the check. |
| `test-preview` | Show app test triggers, runner and suite counts without running test bodies. |
| `run-tests [--suite NAME] [--workers N] [--changed] [arguments]` | Runs the app's tests (`code/tests`, or as the project's pytest configuration says); other arguments go to pytest or unittest. See [Test selection](#test-selection). |
| `check-migration` | Lists what an app moved onto the launcher may still need to change (pip installs, `os._exit()`, tests run-tests misses, checker settings) and offers to add the launcher to Ruff/Pyrefly settings. Setup runs it once. |
| `settings-diff` | Show which developer settings differ from their defaults. |
| `startup-profile` | Starts the app once in terminal mode and reports stage and cumulative times through the first observed window. |
| `import-times` | Lists the slowest imports at the start of the app, without starting it. See [Startup timing](#startup-timing). |
| `status [--copy]` | Settings, uv, Python, environment, lock file, shortcuts and errors the launcher ignored on purpose. Works without uv. |
| `clean` | Deletes logs, crash logs or per-run diagnostics. |
| `remove-shortcuts` | Removes every shortcut Setup created. Run Setup to create them again. |
| `make-self-contained` | Copies uv and Python into `generated/` and switches the settings to them, so the folder runs on other PCs without internet. Shows what it changes and asks first. |
| `undo-self-contained` | The way back: sets `python_source`, `uv_prefer` and `uv_install_if_missing` to what they were before `make-self-contained`, so the app uses the uv and Python of this PC again. Shows the changes and asks first. Then run Setup; it rebuilds the environment with the same package versions (with internet if uv, Python or a package is missing). The copies in `generated/uv` and `generated/pythons` can then be deleted. |
| `update-launcher [--check] [--zip PATH] [--allow-major]` | Updates `DONT_CHANGE` to the newest PyApp-Template release (or a downloaded `.zip`). Shows the versions, the changelog, new and removed settings and the changed files, and asks first. Refuses a new major version without `--allow-major`. The swap happens in a new window after this one closes; the previous version stays in `generated/backups`. Changes to installed or prepared release files after preview cancel the swap. |

### Update the app

`update-app` installs another release of your app in a downloaded copy of it. Users reach it through *Check for
updates* and *Change version* in the taskbar menu. Both titles show the installed version. Run Setup after changing
`app_version` yourself. In a Git checkout, use `git pull`. A compiled `.exe` [updates itself](compilation/README.md#version-details-and-update-check).

| Command | What it does |
| --- | --- |
| `update-app` | Installs the newest release. Shows the release notes and the files that change, and asks first. |
| `update-app 1.2.0` | Installs that release, newer or older. |
| `update-app --choose` | Lists the releases to choose from. `--list` only shows them. |
| `update-app --check` | Shows what would change. |
| `update-app --undo` | Goes back to the version before the last update. |
| `update-app --zip PATH` | Uses a downloaded **Source code (zip)**, for example without internet. |

It compares the files of the installed release with those of the new one, so no folder has to be declared:

- Files your app shipped are added, replaced or removed. Everything else in the folder stays: settings, window
  layout, logs, saved files and packages for one PC. The configured settings file and `generated/app-data/` are
  protected even if a release ships files there.
- A shipped file that was changed on this PC is listed, saved in the backup and replaced. List files that users are
  meant to edit in `keep_on_update`, for example `["code/presets"]`: they stay even if a release ships
  a new one. If a new version no longer has a changed file, it stays.
- If the files of the installed release cannot be found on GitHub, nothing is removed.
- The download is compared with the checksums of the release's files on GitHub. If they differ, nothing is changed. A
  ZIP given with `--zip` is not compared.

If the app is running, it is closed once you confirm. A new window changes the files after this one closes, then runs
Setup. From the taskbar menu, this window closes by itself. If a file cannot be written, all files are put
back. Each update keeps `generated/backups/app-<time>/` with the previous files, a copy of the settings and window
layout, and `Restore this version.cmd`, which also works after a power cut or when the new version does not start. The
folder can be deleted. After an update that worked, only the newest three stay, so copy your own edits out of an older one in
time. An older version may not read settings saved by a newer one.

### Startup timing

Type `startup-profile` in the menu or run `code\pyapp\DONT_CHANGE\B\run.bat dev startup-profile`.
This starts the real app. Close it before repeating for a warm launch. The report includes
bootstrap (including approximate uv/Python lookup), environment cache status, watchdog,
wrapper readiness and window detection. The last interval includes app imports, initialization
and detection delay. It waits up to ten seconds after startup for a window. A timeout leaves
the app running. No timing files are kept.

`import-times` shows which imports take long. It runs only the import statements that the main script reaches at its
start, three times, and shows the fastest run: the time per package, and for your own code per module. "First imported
by" names the module of yours that loads the package. If the package isn't needed at the start, move its import into the
function that uses it. Modules that open a device or a window while they are imported do so here too.

### GitHub

| Command | What it does |
| --- | --- |
| `report-problem` | Opens the app's configured problem report form with version details. |
| `request-feature` | Opens the app's configured feature request form. |
| `check-for-updates` | Checks GitHub for a newer release of the app and prints the result. |
| `release-app [version]` | Prepares a release: refuses uncommitted changes, sets `app_version` and an empty `github_repository`, dates the `## unreleased` entry in `CHANGELOG.md`, updates `version` and `date-released` in an existing `CITATION.cff`, commits these files, adds the tag and shows the release text. Before it asks to continue, it lists packages with newer versions for the app's Python. `version` is `patch`, `minor`, `major` or e.g. `1.2.0`. Never pushes. See [Release your app](MANUAL.md#release-your-app). |

**App checks.** The menu asks for the levels on each run; Enter uses `project`. On the command
line `project` is the default too:

- Ruff levels: `project` (project configuration or Ruff defaults), `basic` (`E4,E7,E9,F`) and
  `strict` (`E,F,I,B,UP`). The last two set Ruff's rule selection for this run. Formatting is
  checked at every level.
- Pyrefly presets: `project` (project configuration or the `default` preset), `basic`,
  `default`, `strict` and `all`.

The checks read the saved files, skip `app_check_exclude_folders` and change nothing.

### Typical workflows

- **New dependency:** add it to `packages` and start the app, or run `add requests` → test →
  commit `developer_settings.py` and `generated/uv.lock`.
- **Existing code with imports:** `find-imports` → review → add.
- **Existing code with a requirements.txt or pyproject.toml:** put it into `code`; Setup (or
  `package-files`) offers to take over its packages.
- **New Python version:** `change-python 3.13` → keep versions → test → commit
  `developer_settings.py`, `generated/.python-version` and `generated/uv.lock`.
- **A folder that runs offline on another PC:** `make-self-contained` → copy the whole folder
  (a Git clone lacks the local uv, Python and packages) → run Setup there once.
  Undo it with `undo-self-contained`, then run Setup.

## The app's tests: code/tests

The app's own tests live next to its code, in `code/tests`: files named `test_*.py` with
`unittest.TestCase` classes (or pytest functions, once pytest is in `packages`).
`code/tests/run_all_tests.cmd` (or `run-tests` in the developer tools) runs them with the app's
environment. `test_example.py` explains how a test works with a few small examples to replace,
and includes a smoke test that compiles the app's Python files without running them.
`TEST_APP_START = True` at its top adds a test that starts the app for a few seconds and fails if it
ends with an error. It is off by default because it really runs the app, with its windows, devices and files.
Add a fast check of a real operation, such as parsing a small input, before relying on smoke
tests to catch behavior changes. What only the tests import (pytest, ...) is not suggested by `find-imports`.

Tests elsewhere, e.g. an existing app's `code/src/tests`: configure pytest in the `code` folder
(`[tool.pytest.ini_options]` with `testpaths` and `pythonpath` in `pyproject.toml`, or a `pytest.ini`).
A pytest configuration in the project folder works too and takes precedence.
`run-tests` then runs pytest from that file's folder with that configuration instead of `code/tests`.
If the app lacks pytest, uv supplies it temporarily for `run-tests` and for Pyrefly in the developer
tools, Git hooks and GitHub Actions. The app's environment stays unchanged. Without a project
pytest configuration, Pyrefly uses the app's Python directly.

The test output includes skip reasons. With pytest, pass your own `-r` flags to choose the
summary instead. A skipped test was selected but did not run. Tests outside the chosen suite
are not selected and do not produce skip messages.

Interactive app and launcher tests, app checks and local builds show the outcome first in the
window title. On supported terminals the taskbar also highlights success or failure until you
return to the menu or close the window. Windows Terminal can show progress in the tab too.
The exit code still decides whether automated checks pass.

### Test selection

Leave `test_runs = {}` for the original behavior. The optional `"tests"` entry in `git_hooks`
runs the project tests before every push. The checks workflow runs them in GitHub Actions.
With this default, automatic runs use the project's own discovery rules. Opt in before
adding manual tests that should stay out of automatic runs.

For shorter development pushes, set this in `code/pyapp/developer_settings.py` and run Setup.

```python
git_hooks = ["leaks", "ruff", "pyrefly"]
github_actions = ["leaks-all", "checks-all"]
test_runs = {
    "commit": None,
    "push": "smoke",
    "push_main": "all",
    "github_actions": "standard",
    "scheduled": "slow",  # optional, Mondays at 03:17 UTC
}
```

- Use **Developer Tools > Project > test-preview** or
  `code\pyapp\DONT_CHANGE\B\run.bat dev test-preview` to inspect the configured rules after
  Setup, the runner and counts for each suite. Collection prepares the app environment,
  imports test modules and calls discovery hooks. It skips test bodies. Counts use the
  current working files and can differ from another revision. Suites overlap.
- `commit_main` optionally overrides `commit` on main. `push_main` overrides `push` for
  main and tags. Local settings choose the checks. App tests use temporary Git checkouts
  of the staged index on commit and each distinct submitted commit on push. If branches or
  tags share one commit but request different suites, that commit runs `all` once.
  Deletions and documentation-only changes (Markdown or reStructuredText) skip configured
  push suites. An uncertain diff still runs tests.
- Each checkout uses its submitted launcher, app code and test configuration. Its app environment
  may need to be created, so the first run can require access to package sources. Commit needed
  files and fixtures. Ignored and unstaged files are absent. A missing launcher, submodule or
  symlink blocks the snapshot check. The Pyrefly commit hook checks staged sources with the
  local app interpreter. Manual `run-tests` continues to use the working files.
- `github_actions` selects tests in the checks workflow enabled by `checks-main` or
  `checks-all`. The separate `scheduled` workflow also supports manual dispatch.
  Use `None` to turn off tests for an event. Explicit push rules take precedence over
  the legacy `"tests"` entry. With a nonempty `test_runs`, plain `run-tests` defaults to `all`.
  The checks workflow skips its checks if they already passed with the same files in the same
  week. Changes to `.md` and `.rst` files do not count. If your tests read such a file, start
  the workflow by hand after changing it: a manual run always checks everything.
- A GitHub run's summary page lists the failed tests with their reasons, so you rarely need the log.
- With pytest, `app_test_workers = 4` runs four tests at a time, also on GitHub. Try it first with
  `run-tests --workers 4`, several times. Tests with time limits, often GUI tests, can fail on a busy
  PC. GitHub's PCs are slower, so tests that pass in parallel on yours can still fail there. Use
  `run-tests --workers 4` on your PC and keep the setting at 1 in that case.
- If people also use your app in their own, older Python, set for example `test_python_versions = ["3.10"]`. The GitHub
  checks then run the tests on it too, with the newest packages that your `packages` setting allows.
  `run-tests --python 3.10` does the same on your PC, without changing the app's environment.
- `run-tests --changed` (pytest and a local PC only) runs the tests affected by changed Python code. The first
  run takes all tests to learn what each one uses. It can miss changes to data files and to
  code run in other processes, so run all tests before a release.
- For a project with only unittest tests, no pytest installation or `pyproject.toml` is
  required. Start the method name with the prefix in the table below.
- Open **Developer Tools → run-tests** or use
  `code\pyapp\DONT_CHANGE\B\run.bat dev run-tests --suite smoke`. Append runner options
  such as `-v` or `-k name`. A named suite that selects zero tests fails.
  Named unittest runs also filter nested suites returned by `load_tests` and reject
  unsupported custom suite types. Discovery still imports test modules. Keep hardware
  access and interactive prompts inside manual tests.

| Suite | pytest | unittest method | Also included in |
| --- | --- | --- | --- |
| `smoke` | `@pytest.mark.smoke` | `test_smoke_…` | standard, all |
| `standard` | Unmarked | Other `test_…` | all |
| `slow` | `@pytest.mark.slow` | `test_slow_…` | all |
| `manual` | `@pytest.mark.manual` | `test_manual_…` | Explicit manual runs only |

The pytest runner also recognizes the method prefixes. Manual takes priority over slow,
then smoke. Only PyApp applies this selection. Direct pytest or unittest discovery follows
the project's own rules, so guard hardware access inside tests and avoid it at import time.

## icons/

`icon.png` is the picture; `regenerate icons.cmd` makes the window and shortcut icons from it,
each with a small symbol (Settings, STOP, Logs, ...), at every size Windows needs. Replace
`icon.png`, regenerate, then run Setup so the shortcuts show the new icons. A single `.ico` can
also be replaced by your own: the generator asks before replacing it. Details, including which
icon is shown where: [icons/README.md](icons/README.md).

## generated/

The launcher creates and maintains this folder. Change packages and the Python version in
[developer_settings.py](developer_settings.py) or through the [developer tools](#developer-tools).

| Item | What it is | Git |
| --- | --- | --- |
| `uv.lock` | Exact package versions, with hashes | Commit |
| `app-data/` | [Portable settings profiles](#versioned-user-state) and their backups. Keep this folder when cleaning or updating the app. | Ignored |
| `.python-version` | The Python version the project uses | Commit |
| `auto_generated_icons.json` | Records which icons in `icons/` the launcher generated from your own `icon.png`, so it can update them and ask before replacing other icons; absent while the default picture is used | Commit |
| `pyproject.toml` | Generated from `developer_settings.py`. With editable settings, `uv add` changes are copied into `packages`. With a read-only project source, generated edits are discarded. | Ignored |
| `local_packages.json` | Requirements saved by [local installs](#packages-for-one-pc), including vendor wheel paths. Keep this file when updating the app. | Ignored |
| `.venv/` | The app's Python environment | Ignored |
| `uv/` | Local copy of uv when configured, for example after `make-self-contained` | Ignored |
| `pythons/` | Python installed for this project when `python_source = "local"` | Ignored |
| `self_contained_undo.json` | The settings from before `make-self-contained`, for `undo-self-contained` | Ignored |
| `uv-cache/` | Local download cache when `uv_cache = "local"` | Ignored |
| `backups/` | The previous launcher after `update-launcher` and the previous app files after `update-app`. Keeps the newest three of each; an update that worked deletes older ones, but never the backup of an interrupted update. | Ignored |
| `app_files.json` | The files of the installed release after `update-app` | Ignored |
| `update/` | Temporary: what `update-launcher` or `update-app` downloaded; safe to delete when no update is running | Ignored |
| `shortcuts_created_by_setup.json` | Shortcuts Setup created on this PC, so it can remove old ones | Ignored |
| `browser_terminal_key.txt` | The secret part of the browser terminal address on this PC. Keeping it preserves bookmarks. Whoever can read the project folder can read it. | Ignored |
| `registered_app_ids.json` | The taskbar identities Setup registered with Windows for notifications on this PC, so it can remove old ones | Ignored |
| `jump_list_icons/` | Jump list icons made from your own `icons/<name>_symbol.png` pictures; Setup makes them again when missing | Ignored |
| `always_on_top.json` | The last choice of the jump list's "Always on top (on/off)", used at the next start, on this PC | Ignored |
| `app_window_placement.json` | Where and how large the app's window was when it last closed (`remember_app_window_placement`), on this PC | Ignored |
| `splash_message_index.txt` | Which line of `splash_screen_messages` the next start shows, on this PC | Ignored |

Launcher updates keep the paths listed in `PROTECTED_PROJECT_FILES` in
[DONT_CHANGE/pyapp_settings.py](DONT_CHANGE/pyapp_settings.py). The next start rebuilds a
deleted `.venv/`. It also recreates a deleted `uv.lock`, which can select different package
versions.

## fallback_start/ and Linux

If the launcher itself is broken, `Start without launcher.cmd` still starts the app: with the
app's environment (`generated/.venv`), or with the default Python when that is missing or broken.
It first shows the main script, Python, the packages (installed or missing) and their folders.
There is no setup, no package installation, no log, no crash log and no STOP shortcut; run Setup
to repair the launcher.

On Linux, where the launcher does not run, `sh "Start without launcher --LINUX.sh"` starts the
app with a Python you choose at the top of the file; it installs nothing. To see the app run on
Linux from Windows, build it and use **Test a Linux build** in the compilation menu (WSL).
[fallback_start/README.md](fallback_start/README.md) has the details of both.

## Git

This folder's `.gitignore` starts with `!/**/*`, keeping source, settings, tools, icons and
tests eligible for Git even when a parent file ignores their extensions or subfolder names.
Later rules exclude Python bytecode, virtual environments and tool caches again. More deeply
nested ignore files still control launcher temporary files, test temporary files and release zips.
`generated/` is ignored except for `uv.lock`, `.python-version` and `auto_generated_icons.json`:
commit them together with the change that produced them.

If an ancestor rule ignores `code/` or `code/pyapp/` itself, Git never reaches this file.
Re-include those folders in the root `.gitignore`, after the conflicting rule:

```gitignore
!/code/
!/code/pyapp/
```

These rules make untracked files eligible for `git add`; they do not stage, commit or push
anything, and they do not remove files that are already tracked. To explain why a path is
ignored, run `pyapp_tools/checks/single/check_repository.bat --why PATH` inside `DONT_CHANGE`.

### Screenshots for your README

For a public GitHub app, keep large screenshots and animated WebPs on a separate
`media` branch. They appear in the README without adding files to your release ZIP.
Readers need internet access to see them. Keep icons and any files the app opens
in the app itself.

1. In PowerShell, open your app repository. With a recent version of Git, use
   [a worktree](https://git-scm.com/docs/git-worktree) to create a folder **beside**
   your app. It starts on an empty branch. Your app folder stays on its usual branch.

   ```powershell
   git worktree add --orphan -b media ..\app-media
   ```

2. Copy a screenshot named `demo.png` into `app-media`. Check it for private information.
   From your app folder, publish just that file to your own GitHub repository.

   ```powershell
   git -C ..\app-media add -- demo.png
   git -C ..\app-media commit -m "Add demo screenshot"
   git -C ..\app-media push -u origin media
   ```

3. In your app's `README.md`, replace `OWNER` and `REPO` with your GitHub account and
   repository name. Describe what the screenshot shows.

   ```markdown
   ![The main window after opening a sample file](https://raw.githubusercontent.com/OWNER/REPO/media/demo.png)
   ```

Open the README on GitHub to check the image. To update it, replace `demo.png` in
`app-media` and repeat step 2. If `media` already exists, use
`git worktree add ..\app-media media` to open it in a new folder. A full Git clone
can still download the [history of other branches](https://git-scm.com/docs/git-clone).

## What you can delete

None of these is needed to run your app (paths from the project folder):

| Delete | What it is |
| --- | --- |
| `.github/workflows/pyapp-template-*.yml` | The template's own test workflows; they do nothing in your app. Setup removes them if unchanged. |
| `.github/CONTRIBUTING.md` | How to work on the template itself. Setup removes it if unchanged. |
| `.github/SECURITY.md` | Where to report a security problem in the template. Setup removes it if unchanged. |
| `AGENTS.md` | Instructions for AI coding agents. Keep it if you use one. |
| `code/pyapp/MANUAL.md` | The manual of PyApp-Template, which is also [on GitHub](https://github.com/FlorianLindinger/PyApp-Template/blob/main/code/pyapp/MANUAL.md). |
| `code/pyproject.toml` | Ruff, Pyrefly and pytest settings. Without it, the checks use the tools' defaults. |
| `code/pyapp_api.py` | Only needed if your code uses `import pyapp_api` and also runs without the launcher. |
| `code/main.py`, `code/pyapp/default_settings.py` | The example app and shipped settings defaults. Point `main_script_path` at your main file. Set `user_settings_path = ""` to disable the Settings shortcut. |
| `code/pyapp/compilation` | Only needed to build an `.exe`. The compilation tools then use the shipped presets. |
| `code/pyapp/icons/*.cmd` | Icon helpers. To regenerate without them: `code\pyapp\DONT_CHANGE\B\run.bat icons`. |
| `code/pyapp/bugs_and_feature_requests` | Shortcuts to the issue forms; the jump list and `pyapp_api.report_issue()` do not need them. |
| `code/pyapp/DONT_CHANGE/browser_terminal/tests` | The browser terminal's own tests. |
| `code/pyapp/DONT_CHANGE/pyapp_tools` | Tools for maintaining the template (release, tests on all Pythons, leak check, Git hooks). It also holds the launcher's tests. Keep it for the Developer Tools app checks, `git_hooks`, or if a leak or app-check workflow is enabled in `github_actions`. |

Anything deleted inside `DONT_CHANGE` returns when you update the launcher; delete it again then.
Keep `LICENSE`, `THIRD_PARTY_NOTICES.md` and `code/pyapp/DONT_CHANGE/LICENSE.md`.

## DONT_CHANGE/

The launcher: the batch files the shortcuts start, the Python code that prepares the environment
and runs the app, its data and its own tests. To update it, run `update-launcher` (or replace the
whole folder with the one of a newer template version); everything else in your project stays.
What it keeps the same between versions (file names, commands, settings) is listed in
`pyapp_settings.py` (`PROTECTED_*`). How it works: [DONT_CHANGE/README.md](DONT_CHANGE/README.md);
changes: [DONT_CHANGE/CHANGELOG.md](DONT_CHANGE/CHANGELOG.md).
