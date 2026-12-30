# PyApp-Template launcher changelog

What changed for people who update their apps. [Versions](README.md#versions) explains the numbers.

## unreleased

## 2.6.0 - 2026-12-30

- **Fixed: toolkit apps with background threads could freeze**, very rarely. [Details](toolkit/CHANGELOG.md).
- **Old backups are deleted after an update that worked.** `generated/backups` keeps the newest three of the launcher and the
  newest three of the app. The backup of an interrupted update always stays. Before, all of them stayed.
- **Windows builds are now in `compilation/output/<preset>`**, without the folder `windows` between them. Linux builds stay in
  `output/linux`. Builds in the old `output/windows` stay there: delete them when you no longer need them. A preset named like
  a folder with several builds, such as `linux`, builds into `linux-build`, so a rebuild cannot delete the others.
- **The output folder opens when a build has finished**, with the new file selected. For the question as before, set
  `"open_folder": false` in `all-windows-builds` or `all-linux-builds` of `compilation/modifiable_presets.json`.
- `DONT_CHANGE/data/project_files` is now `data/files`, which shortens the longest path by 8 characters. Nothing to do. If VS
  Code reports problems in that folder, change the name in your `.vscode/settings.json` too.
- **Some internal scripts moved:** in `DONT_CHANGE/scripts`, the settings scripts are now in `settings/`, the helpers of
  `pyapp_api` in `app_api/` and the build scripts in `dev_tools/compiling/`. Nothing to do unless your code or tests import
  them. Import only `pyapp_api`, `settings` and the toolkit: everything in `scripts` is internal and can move in any version.
- **Shared reports hide more secrets:** tokens such as `token=...`, tokens in addresses, `DB_PASS=...`, cookies, JSON Web
  Tokens and Hugging Face tokens. Still look at a report before you send it.
- **`update-app` compares the downloaded release with the checksums of its files on GitHub** and changes nothing if they
  differ or cannot be read. This finds damaged or mixed-up downloads. It does not protect against somebody who controls
  the repository. A ZIP given with `--zip` is not compared.
- **Fixed: `update-launcher` could replace files that an open window still used**, if that window stayed open for more
  than 10 minutes. The update now stops, also if the app was started meanwhile.
- **Fixed: Setup named a backup folder that does not exist** when it explains how to repair an interrupted launcher update.
- **Fixed: a browser terminal page that stopped reading**, for example paused in the browser's developer tools, stopped
  the app and the other pages. The page now catches up when it reads again.
- **Fixed: "access denied" when two Windows users start the app from the same folder**, or one user starts it both with
  and without administrator rights.
- **The crash window reminds people to check the text for passwords** before they share a report, also in compiled apps.
- Fixed: a download that ended early during Setup showed a traceback instead of what to do.
- `licenses.txt` recognizes the old name of the LGPL ("GNU Library General Public License") and license expressions with
  brackets, such as `(MIT OR GPL-3.0-only) AND LGPL-2.1-only`. It also names LGPL packages with exceptions, such as `psycopg2`.
- **`release-app` updates `CITATION.cff`:** if the project has one, the tool sets `version` and `date-released` in the
  release commit. Before, you had to do it by hand.
- The [developer checklist](../DEVELOPER_CHECKLIST.md#8-for-each-release) says in which order to build, test, tag and
  publish an `.exe`, has a place for your app's own steps and explains what to do if a release goes wrong.
- **New: `licenses.txt` in a compiled app names its LGPL libraries**, such as PySide6 or FFmpeg in `opencv-python`, where
  to get their source code and how to use the program with your own version of them. With `github_repository` set, it
  sends people to your app's source code. `compile-app` tells you what these libraries ask for.
- **New: `compile-app` warns about packages that are only under the GPL**, such as PyQt6: a program that contains one may
  be shared only under the GPL, with its source code. The build continues.
- **New: without a taskbar menu, `compile-app` saves `licenses.txt` beside the `.exe`** and reminds you to share it,
  because nothing in the program opens it then. GitHub builds add it to the release. If you compile on GitHub, run
  Setup and commit the updated workflow file.
- The [developer checklist](../DEVELOPER_CHECKLIST.md#7-before-you-share-it) has a sentence for your README about the
  licenses in the `.exe`. [For each release](../DEVELOPER_CHECKLIST.md#8-for-each-release), it reminds you to check your
  license texts after a package change.
- **Toolkit: lists fade in** and no longer seem to open twice, and sidebar sections slide open and closed. [Details](toolkit/CHANGELOG.md).

## 2.5.0 - 2026-12-29

- **New: a monthly GitHub issue with newer package versions.** Add `"updates-monthly"` to `github_actions`, run Setup
  and commit the new workflow file. GitHub then lists newer versions of your main packages in one issue, updates it
  every month and closes it when there is nothing left to do. Versions that another package does not allow yet are
  marked as waiting and open no issue. It is off by default and changes no packages.
  [Details](../README.md#monthly-issue-with-newer-package-versions).
- **New: `compile-app` shows what makes your `.exe` large:** the largest packages, and a warning if a tool that only
  developers need, such as pytest, got into it, with the option that leaves it out.
- **New: help if a compiled app misses a module or file.** If the `.exe` fails in the start test (`compile-app --release`
  and GitHub builds), the message names the line to add to the build settings, e.g. `"include_packages": ["my_plugins"]`.
- **New developer tool `import-times`** lists the slowest imports at the start of your app and which of your modules
  imports them first. The app itself does not start. [Details](../README.md#startup-timing).
- **New: copy `status` for a bug report**, without your name, the app's name and folders: enter `c` after it in the menu,
  or run `status --copy`.
- **New overview of all main features:** [What you get](../MANUAL.md#what-you-get) in the manual.
- `release-app` says why a newer package version is excluded: by your own limit, or by which other package.
- **`developer_settings.py` is easier to read:** Quick start has only the most important settings, the rest is sorted by
  topic, and the comments are shorter. The details are now in the [manual](../MANUAL.md#setting-details). Your own file
  stays as it is.
- **Fewer settings and clearer names.** The old names still work in your file, so you don't need to change anything:

  | Old | New |
  | --- | --- |
  | `start_minimized`, `start_maximized` | `start_window = "normal"`, `"minimized"` or `"maximized"` |
  | `use_shortcut_start_folder = True` | `working_directory = "<shortcut>"` |
  | `hide_minimize_button`, `hide_maximize_button` | `terminal_allow_minimize = False`, `terminal_allow_maximize = False` |
  | `allow_minimize`, `allow_maximize` | `terminal_allow_minimize`, `terminal_allow_maximize` |
  | `always_on_top` | `terminal_always_on_top` (`app_window_always_on_top` is for the app's own windows) |
  | `title_after_success`, `title_after_failure`, `title_after_keyboard_interrupt` | `terminal_title_after_...` |
  | `start_with_windows = True`, `windows_startup_launch_mode` | `start_with_windows = "no_terminal"`, `"terminal"` or `"browser"` (`""`: off) |

  If you hide a button of the classic console, the command in the window's menu is now blocked too. If you add
  `start_window`, delete `start_minimized` and `start_maximized`.
- **The terminal's title can say what happened:** `{message}`, `{exit_code}`, `{outcome}` and `{log_path}` are filled in
  when the app ends, e.g. `terminal_title_after_failure = f"[Failure] {program_name}: {{message}}"`. Notification texts
  have `{exit_code}` too.
- **The crash window always offers to copy the report.** `crash_report_copy_button` has no effect and can be deleted.
  The copied report has no variable values. Home folders, e-mail addresses, the names of the PC and the user, and
  recognized passwords and keys are replaced.
- **Shared reports hide more:** also IP addresses and passwords without quotes, such as `password=...`. For what only your
  app knows, such as customer names, call `pyapp_api.hide_in_reports("Example GmbH")`. This applies to the copied crash
  report, the issue form and `report_issue()`. Logs and crash logs on the PC stay complete.
- **Terminals always wrap long lines.** `wrap_terminal_output` has no effect and can be deleted. With `False`, the end of
  a long line was not readable in Windows Terminal and the classic console. For wide tables, use the browser terminal and
  turn off its **Wrap lines** switch.
- **The leak check on GitHub is faster for apps with many commits:** it checks the current files and only the new
  commits. It still checks the whole history on its first run, after its rules change and when you start it by hand. A
  leak that is only in old commits is therefore reported once, not on every push. Run Setup and commit the changed
  workflow.
- **Fixed: app updates no longer treat other line endings as your users' changes.** This happened if you shared your app
  as a ZIP of your own folder: its text files can have other line endings than the ZIP from GitHub. The update then
  listed files nobody had changed and kept files that the new version had removed.
- **Fixed: the start test of a build missed crashes** if the app has its own `user_data_folder` or keeps its data beside
  the `.exe`. A broken `.exe` could then be released by the GitHub build. If a crash was found, the message showed the
  file with the variables instead of the error.

## 2.4.0 - 2026-12-28

**What to do:** run `update-launcher`, then Setup.

- **Toolkit:** windows open faster. New are copies of the last used and the important settings on top of the sidebar,
  safe saving of files, and a record of what the app did while its window hung. [Details](toolkit/CHANGELOG.md).
- **Shorter README, new manual:** the README is now a start page. Everything else moved to `code/pyapp/MANUAL.md`, so it
  stays in your project when you replace the README. Existing apps get the file with `Create missing project files.cmd`.
- **`release-app` shows newer package versions** for the app's Python before it asks to continue, also those your
  version limits exclude. It changes no packages.
- **Task Manager shows your app's name** on its **Details** tab instead of `python.exe`: apps now run from a small copy
  of it named after `program_name`. If that is not possible, for example because of a company policy, they start as
  before. Worker processes are still called `python.exe`. What the new name can change:
  - PySide6 and PyQt apps that never call `setApplicationName()` have the `.exe` name as their application name. If yours
    also saves files in `QStandardPaths` app folders or uses Qt WebEngine, call `setApplicationName("python")` to keep
    using the old folders.
  - Windows can ask once more whether the app may accept network connections.
- **The default icon has no blue background anymore:** the puzzle box now has a dark outline instead. Apps without
  their own `icon.png` get it with `code/pyapp/icons/regenerate icons.cmd`, then Setup.
- **Ready-made tests for toolkit windows** find icons that disappear in the dark theme, texts that are cut off, settings
  that are not saved and more. [Add them to your app](toolkit/README.md#test-your-window).
- **Test older Python versions too:** `test_python_versions = ["3.10"]` lets the GitHub checks run your app's tests on
  Python 3.10 as well, and `run-tests --python 3.10` does so on your PC.
- **Fixed: toolkit windows could lose saved settings** if the function of one setting failed at the start, for example
  because a device was off.
- **Toolkit windows warn in the log** if two settings have the same object name, because only one of them is saved.
- **Fixed: the leak check on GitHub** now scans all commits of a pull request with Gitleaks. After a second push it
  scanned only the new ones. Run Setup and commit the changed workflow.
- **The GitHub workflow that compiles your app is safer:** your app's packages now run in a job without the right to
  sign or publish. A second job does that. If you use it, commit the changed workflow after Setup. If you added code
  signing to your own copy, see the [new steps](../DEVELOPER_CHECKLIST.md#optional--sign-the-windows-executable).
- `open_folder_path` can start in the user's Documents folder: `"{documents}/{program_name}"`.
- **`pyapp_api.reset_settings()`**, for a "Restore defaults" button: it backs up the user's `settings.py` in the app's data
  folder and restores `default_settings.py`. It works in compiled apps too.
- **Fixed: `add_packages()` in a compiled app could install a very old version** of a package without a message, if one
  of its dependencies had no ready-made wheel. It now installs the newest version and builds such dependencies. If that
  fails, it still takes versions with wheels, and the log says so.
- `pyapp_api.on_battery()` tells whether the computer runs on its battery.
- **`uvx pyapp-template new` accepts an empty folder** with the app's name instead of stopping. `add` with a missing
  folder now points to `new`.
- **`uvx pyapp-template add` works without a `code` folder:** it lists the files it would move into one and asks first.
- `uvx pyapp-template` alone explains both commands instead of showing an error. `new` and `add` say what to do next,
  and `--version` shows the version, which is now the same as that of the PyApp-Template release.

## 2.3.0 - 2026-12-26

**What to do:** run `update-launcher`, then Setup.

- **Toolkit for PySide6 apps:** `code/pyapp/DONT_CHANGE/toolkit` has a window with a settings sidebar, widgets that
  remember their values, movable tabs and background tasks. It is optional: apps that don't import it need no extra
  packages. A demo shows every part with the code to copy.
  [Start an app with it](toolkit/README.md#start-an-app-with-it). It has its own [changelog](toolkit/CHANGELOG.md).
- **New default icon:** a glowing puzzle box. Apps without their own `icon.png` get it with
  `code/pyapp/icons/regenerate icons.cmd`, then Setup.
- Type checkers accept a PySide6 `QMainWindow` in `save_qt_window()` and `restore_qt_window()`.

## 2.2.0 - 2026-12-23

**What to do:** run `update-launcher`, then Setup. If GitHub builds your `.exe`, commit the changed workflow.

The [developer checklist](data/files/code/pyapp/DEVELOPER_CHECKLIST.md#secure-the-repository-on-github)
explains step by step which security settings to turn on in your GitHub repository, and why.
It also explains how to [sign your `.exe` with SignPath](data/files/code/pyapp/DEVELOPER_CHECKLIST.md#optional--sign-the-windows-executable),
which is free for open-source apps, and how to [get a DOI from Zenodo](data/files/code/pyapp/DEVELOPER_CHECKLIST.md#optional--make-your-app-citable-with-a-doi),
so that papers can cite your app.

- **Works with immutable releases:** the build workflow creates a draft, adds the files and publishes it last.
  A draft that you saved for the tag gets the files and stays a draft.
- **`release-app` warns outside `main`:** with `compile-main`, GitHub refuses to build a tag that isn't in `main`.
  The tool now tells you to merge first and to upload the tag afterwards.
- **GitHub recognizes your license:** new apps get a `LICENSE` file for the license alone and a
  `THIRD_PARTY_NOTICES.md` for code and files from others. Compiled apps show both under *Licenses*.
  An existing `LICENSE.md` keeps working, and *Create missing project files* adds no second license file.

**Clearer default icon:** the three cubes have dark outlines. Apps without their own `icon.png` get it
with `code/pyapp/icons/regenerate icons.cmd`, then Setup.

The [README](data/files/README.md) now walks you through the demo, your first GitHub release
and updating an app while preserving user data. It also explains every developer setting.
A 14-second animation shows the same demo crashing under `pythonw.exe` and PyApp-Template.
The animation and terminal screenshot now load from GitHub, keeping both out of app and
launcher ZIPs. [Use a media branch for your own app](../README.md#screenshots-for-your-readme).

## 2.1.0 - 2026-12-22

**What to do:** run `update-launcher`, then Setup. Build compiled apps again to get their new features.

**Compiled apps update themselves.** When a newer release has a matching `.exe`, the program offers to install it:
it downloads the file, compares the checksum from GitHub, asks before the restart and replaces the old `.exe`.
*Check for updates* in the taskbar menu does the same at any time. Before, both only opened the release page.
Versions that are already installed still open the page, so their users get this with their next manual update. See
[the requirements](../compilation/README.md#version-details-and-update-check).

**Compiled apps follow more settings:**

- `execution_timeout_seconds`, `working_directory`, `on_ctrl_c` and the prefixes for prints, input and logs.
- Console builds that open their own window have its colors, title, banner, opacity, buttons and `confirm_on_close`,
  show the result at the end and **stay open until Enter**, unless `on_success`, `on_failure` or `on_ctrl_c` contains
  `close` for that end. Programs started from a script or an open terminal still end at once.
- `close`, `flash`, `highlight` and `to_front` in `on_success` and `on_failure`, in console and browser builds.
- Crash logs come with the values of the variables, in a second file that is never sent with a problem report.
- `raise SystemExit(1)` counts as a failure, like `sys.exit(1)`.

**Other changes:**

- `import settings` also has the settings that an update of your app added to `default_settings.py`, when the user's
  older `settings.py` does not name them. Before, the app failed with an `AttributeError`. The user's file stays as it is.
- *Change version* also appears in the taskbar menu of apps whose `taskbar_jump_list` is older than this entry.
  Set `"change_version": "off"` to hide it.

## 2.0.0 - 2026-12-22

**What to do:** run `update-launcher --allow-major`, then Setup.

**Settings and logs move to Documents.** If `developer_settings.py` of your app has no `user_state_mode`, its settings,
logs and crash logs are now in `Documents/<program_name>`:

- The next start copies the existing settings file there. The old file and logs stay in the project folder.
  If you edit the old file later, the app asks which one to use.
- The folders of a custom `log_path` or `crash_log_path` are no longer used, only their file names. The files go to
  `Documents/<program_name>/logs` and `crash logs`.
- `developer_settings.py` no longer lists `log_path`, `crash_log_path` and their two `..._is_relative_to_start_folder...`
  settings. Values your app already sets still work: the full path in portable mode, the file name otherwise.
  To choose only the names of the files, set `log_file_name` and `crash_log_file_name`.
- To keep everything where it was, add `user_state_mode = "portable"` to `developer_settings.py`, best before
  the update. To use another folder than Documents, set `user_data_folder`.
- If Documents cannot be written, for example because of Windows ransomware protection or an offline network folder,
  the app uses the project folder for that run and says so.

**New and changed**

- Compiled Windows apps do more of what folder launches do:
  - The taskbar menu has **Minimize to tray**, **Always on top**, **Restart** and **Stop**, and its entries show their own
    icons. Nuitka's single `.exe` has the menu too.
  - `restart_after_crash`, `prevent_sleep`, `keep_display_awake`, `start_with_windows`, `log_file_name` and
    `crash_log_file_name` apply, and the actions `sound`, `notify`, `open_log` and `open_crash_log` of `on_success` and
    `on_failure`. With the default settings, a compiled app now plays the failure sound after an error.
  - `pyapp_api`: `report_error()`, `report_issue()`, `keep_awake()`, `set_title()`, `close_to_tray()` and
    `instance_count()` work.
- `licenses.txt` of compiled apps also has your app's license, the MIT license of PyApp-Template, whose code is in the
  program, and the address of `github_repository`, if set. Replace the placeholder in `LICENSE.md` before you build.
- Titles of prefilled GitHub issues are cleaned like the report. User names with spaces are removed completely.
- `update-launcher` compares its download with the checksum GitHub reports. A download that ends early is a
  clear message instead of a traceback.
- The GitHub Actions of the workflows are pinned to commits, so a moved tag cannot change what they run.
- Browser terminal: xterm.js 6. Full-screen programs that use synchronized output flicker less, and wrapped lines are
  searched correctly. A program can show its progress as a bar and in the tab title (`ESC ] 9 ; 4 ; 1 ; 42 BEL`, as in
  Windows Terminal) and copy text to the clipboard (OSC 52), but not read it. Alt+arrow keys reach the program as such
  instead of as Ctrl+arrow keys.
- New `code/pyapp/DEVELOPER_SETTINGS_EXPLANATION.md`: all settings in one table, to search. Setup adds it and keeps it at the
  version of the launcher.
- A `pyapp_api` function that returns `False` because of an error writes the reason to `tmp/diagnostics.log`.
- The launcher's tests open their windows on a separate, invisible Windows desktop, so they are not in your way.
- The template has a security policy (`.github/SECURITY.md`). Setup removes it from apps, like the contributing guide.
- The browser terminal's description says that everyone who can read the project folder can read its key.
- **update-app** installs another release of your app in a downloaded copy, newer or older, and `--undo` goes back.
  *Check for updates* in the taskbar menu offers it to users, and the new entry *Change version* lists all releases.
  Both show the installed version. Existing apps add `"change_version": "on"` to `taskbar_jump_list`. Only files your
  releases contain change; settings, data and logs stay, also in portable mode. The new setting `keep_on_update` protects shipped files that users edit.
  A running app is closed once the user confirms, and from the taskbar menu the first window closes itself.
- `pyapp_api.data_folder()` returns the folder for files the app saves. It follows `user_state_mode`.
- The developer menu starts with the common tools. **All tools** lists the rest, and typing a name or a part of it
  works everywhere in it. Entries have readable names, and the ones that remove packages or shortcuts are orange.
- The compilation menu asks for Console, No console or Browser first. Enter still builds the default preset. Copies of
  standard presets are hidden until you change them.
- Test runs and release builds with several presets show their progress on the taskbar. A tool that ran for more than
  30 seconds sends a notification if another window is in front. Its last line shows result, duration and output path.
- Linux: `import settings` works when starting without the launcher and in Linux builds. Data goes to
  `~/.local/share/<program_name>`; an existing `~/Documents/<program_name>` stays in use. Differing profiles and
  `ask_yes_no()` without a terminal no longer raise an error. Saved state is protected by a file lock.
- The suggested release text no longer tells users to replace the app folder, which lost portable window layouts and logs.
- Setup names the backup folder when an interrupted `update-launcher` left no launcher.
- Starting an app from source on Linux no longer fails with "Could not determine home directory". Linux
  builds include Tcl/Tk when the app imports tkinter, and the settings that `pyapp_api` reads.
- The Linux submenu lists every folder and single-executable build directly. Linux setup installs all
  packages in one step, so Linux asks for the password once, and not at all when everything is installed.
  An app that fails in Linux is no longer reported as a missing setup.
- Enter in the Linux submenu builds the preset of `all-linux-builds`, by default the folder built with
  Nuitka: it starts without unpacking, and both formats are shared as one archive. `b` goes back.
- *Open Settings* in a compiled app's taskbar menu uses VS Code when it is installed, like the launcher.
- After a build, Enter opens the output folder and `b` goes back.
- The Linux submenu no longer offers to run the app from source. The command `test-linux` still works.
- GUI windows of compiled single `.exe` programs show the project's icon instead of Tk's feather.
- After Ctrl+C, developer tools, checks, tests, Setup and the fallback start keep their window open until you
  press Enter. Before, answering "Terminate batch job (Y/N)?" with Y closed it with its output. The Setup,
  `regenerate icons.cmd` and `run_all_tests.cmd` of an existing app need a copy from the template for this.
- **Test a Linux build** (`run-linux-build`) starts a finished Linux build in WSL and asks which one if
  there are several.
- The compilation menu marks the build that Enter starts in green.
- Opening the output folder after a build uses a new Explorer window and selects the generated file.
- Cancelling *clean* or *package-files* returns directly to the menu, and *export* offers to open its folder.
- Cancelling a developer tool prompt returns directly to its menu. Completed builds show **Done**,
  highlight the terminal in green, and offer to open the output folder. Failed builds show red.
- Compiled Windows apps use the configured app name for default GUI titles, share window settings with
  folder launches, and honor launch arguments, the configured environment, instance handling and
  cooperative shutdown. Configured interpreter-crash recovery runs in a separate process.
- The Linux compilation smoke test builds, extracts and starts both formats. The one-file probe also
  checks bundled data, and the launcher workflow runs both build checks on Ubuntu.

- **Compilation Tools Menu.bat** groups Windows presets and custom builds by Console, No console, and Browser.
  Each mode offers PyInstaller, Nuitka, and Nuitka optimized. **Make portable** is option 0.
  **Build release locally** uses the presets configured for GitHub Actions. The Linux submenu also
  offers WSL setup and testing a finished build.

- The offline Windows check for a self-contained copy now sends input through the Browser shortcut
  and verifies that Stop ends both the app and the browser-terminal host.

- The compiled-app check verifies that it dismisses the uninstall confirmation.

- Check summaries mark passes in green and failures in red. Compiled-app checks clear their
  temporary storage conflicts, and local release archives are checked against the Windows path
  limit without reducing the headroom required for the shipped launcher.
- Nuitka builds exit before the app starts when the startup dialog is cancelled or an existing
  instance is focused.

- Compiled apps can copy the traceback directly from the crash dialog. Folder-preset checks
  include the compiled runtime used by the bundled example and print startup tracebacks.

- Windows EXEs can reload editable settings, open their active log folders, intercept window close
  and minimize to the tray. Builds with `instance_policy = "focus"` restore the existing instance
  when launched again. `pyapp_api.restart()` preserves the launch arguments received by the app
  in both distributions.

- Settings and profile dialogs show the app name in both launcher and EXE runs. Compiled taskbar
  menus and the bundled example's Open Settings button open the selected settings file.
  Apps can expose this action with `pyapp_api.open_settings()`. Windows EXEs also support
  `notify()` and `confirm_close()`.

- Only single-file EXEs with a Licenses taskbar entry create a separate licenses file in app data.
  Folder builds open the bundled notices directly.

- Save GUI preferences and layout in `gui-state.json` in both storage modes. Setup and the
  launcher use hidden `.pyapp-locks/` subfolders for settings and GUI state locks. Existing saved
  profiles remain readable.

- Preferred storage modes check the settings file and enabled log folders before picking a
  location. If the launcher falls back, a GUI profile in the chosen location can open even
  when the other profile is inaccessible.

- Ship Python defaults in `code/pyapp/default_settings.py` and create the separate editable
  `settings.py` during Setup or launch. Existing project settings remain usable.
- `prompt_installed` defaults to installed storage and `prompt_portable` defaults to portable
  storage. Both ask for a location only when existing settings files or GUI profiles differ.
  Existing developer settings with `user_state_mode = "prompt"` load as `"prompt_installed"`.
- Spawned multiprocessing workers import the same editable settings file as the launched app.

- Setup creates the installed user settings file from the project's defaults when the file is
  missing. Interactive Setup can ask which storage location to use.

- Show the installed data folder default as {documents}/{program_name} in developer settings.
  Windows resolves Documents for the current user, including redirected folders and compiled apps.
- Use one installed or portable location for settings, logs, crash logs and GUI state. Installed
  apps default to `Documents/<program_name>` with a configurable `user_data_folder`, keep user
  edits to the seeded `settings.py`, and save GUI state to `gui-state.json`. Launched apps
  can still use `import settings`. Portable launcher runs keep the existing file locations.
- The taskbar menu's default **Open app folder** label applies to new settings and compiled builds.
  Existing apps with a custom `jump_list_labels` entry can change it and rerun Setup.

- The agent guide suggests a fresh session when it would save substantial context and offers
  a handoff prompt with the task and relevant progress.
- New apps keep the four issue shortcuts in `code/pyapp/bugs_and_feature_requests/`.
  Existing apps can keep `code/pyapp/report/` or rename the folder without editing the shortcuts.
- App tests explain skips.
- Setup, tests, checks, builds and longer developer tools show progress in the window title
  and on supported Windows taskbars. Yellow means PyApp needs input or the output needs review.
  Green means success, red means failure. Cancelling clears the bar.
- The developer checklist covers optional Windows signing with SignPath and publishing Python packages on PyPI.
- Generated Windows build workflows allow up to three hours for slow Nuitka builds
  and multiple presets. Run Setup to refresh a generated workflow.
- The developer checklist walks through a first test, Ruff and Pyrefly results, Git hooks and sharing an app.
- The README examples now use `uvx pyapp-template` from PyPI. Creating an app no longer requires Git.
- New apps get a shorter `AGENTS.md` with separate instructions for app and launcher development.
  It recommends focused searches, short check summaries and reusing results when inputs are unchanged.
- `pyapp-template new` uses `App built with PyApp-Template` for the folder and app name when omitted.
- `pyapp-template new` and `add` create files by default. Pass `--setup` to run Setup immediately on Windows.

## 1.2.0 - 2026-12-20

Replace `DONT_CHANGE` and run Setup. Your `developer_settings.py` keeps working as it is.

- **One list per event:** `on_success`, `on_failure` and `on_ctrl_c` say what happens when the app ends, for
  example `on_failure = ["sound", "flash", "notify"]`. They replace 17 on/off settings such as
  `close_after_success` and `play_sound_after_failure`. `update-launcher` lists those as removed, but they still
  work in your file. For each event, use either the list or the old settings, not both.
- **Shorter settings file:** the settings most apps use come first, by topic. The other ones are in one last
  section, "Fine-tuning", which you can fold away. Only new apps get this order.
- **Fewer times in the output:** new apps show no time before each line in the window (`print_prefix` and
  `input_prefix` are empty). The log has the date and the time without seconds before each print, and nothing
  before an input (`log_print_prefix`, `log_input_prefix`). An existing app only changes if its
  `developer_settings.py` lacks these settings.
- New command `pyapp-template` for [uv](https://docs.astral.sh/uv/): `new "My App"` creates an app, and `add` puts the
  launcher into an existing project without changing its files. `--python 3.13` and `--packages pandas PySide6` choose
  what the first Setup installs, and `add` uses the project's own `requirements.txt` or `pyproject.toml`. See
  [its README](pyapp_tools/cli/README.md).
- A missing Git gets a clear message with what it is needed for and how to install it: for packages from a
  `git+` address, `release-app`, and Setup's `git_hooks`, which were silently off before. The developer tool `add`
  says when a package makes Git necessary on every PC.
- When uv is missing and the launcher cannot or may not install it, the message shows the command that does:
  `winget install --id astral-sh.uv`.
- New [developer checklist](https://github.com/FlorianLindinger/PyApp-Template/blob/main/code/pyapp/DEVELOPER_CHECKLIST.md):
  every step from the first start to Git, tests and releases.
- Setup names what is missing and how to get it back when the launcher folder is incomplete or
  `developer_settings.py` is gone. Opened inside a ZIP, it says to extract the ZIP first (an existing app gets
  this one by copying the Setup file from the template).
- **PCs managed by a company**, now tested automatically with a proxy, AppLocker and restricted PowerShell:
  - The first download works behind proxies that replace certificates with the company's own (before: "The
    revocation function was unable to check revocation"). The first Python download respects
    `use_system_certificates` too.
  - Where PowerShell is restricted, a new app is still made completely. One message says that its icons must be
    made on another PC, and a crash shows one line instead of the notification.
  - When Windows blocks uv or Python, also if a policy changed after Setup, the message says what to do: use a
    copy made with `make-self-contained` in a folder where the company allows programs.
- Setup reports missing icons once instead of once per shortcut, and says how to make them.
- Links to the crash log and other files in Windows Terminal also open when the path has characters such as "ü".
- `developer_settings.py` says how to stop the question that newer versions of Windows Terminal ask before they open
  a code line in your editor.
- The app's name now also appears from left to right in the developer tools, and one empty line below it is gone.
- **Compiled apps** (`compile-app`) get more from the launcher:
  - The `.exe` is named after `program_name` (before: after the main script, so usually `main.exe`).
  - Without a console it writes logs, and every build writes crash logs, into `Documents\<program_name>`.
    A crash shows a message with buttons that open the crash log or a filled-in GitHub issue. `"logs": false` in
    `compilation/modifiable_presets.json` turns this off.
  - A single `.exe` without a console shows the splash screen while it unpacks, if normal starts show it.
  - Your own modules that the code loads by name, such as `import_module("src.fitting")`, are included.
  - It can install packages while it runs: `pyapp_api.add_packages("pypylon")` puts them into
    `%LOCALAPPDATA%\<program_name>\packages`, also on a PC without Python. New for your buttons:
    `can_add_packages()`, `added_packages_size()` and `delete_added_packages()`.
  - Its windows have the icon of the `.exe`, unless the app sets one itself.
  - *Report a problem* and *Request a feature* fill in the app's version, Python, Windows and how the program was
    compiled. Feature requests get the versions also without compiling; copy `feature.yml` from the template for that.
  - The license texts of Python and all packages are included. The last entry of the taskbar menu opens them and
    shows the app's version, next to the new *GitHub page*.
  - `pyapp_api.uninstall()` for an "Uninstall…" button: it lists what will be deleted, asks, and moves it to the
    Recycle Bin. People's own files stay. `can_uninstall()` tells whether to show the button.
  - The text of the crash message can be selected and copied.
  - The file's details in Explorer show name, version and copyright.
  - Programs without a console tell about a newer GitHub release once (`check_for_app_updates`).
  - The GitHub build starts the finished program once before publishing it (`"start_test": false` turns this off).
    With `"also_folder": true` it also publishes a single `.exe` as a folder in a `.zip`.
- New in `pyapp_api`: `open_github_page()` for an "Open source" button, `open_help()`, and
  `runtime_info().build` with the compiler of a compiled app.
- The compilation menu compares the presets' advantages and disadvantages (`compilation-help`, or `h` when
  *compile-app* asks for the preset).
- New developer tool `undo-self-contained`: the way back from `make-self-contained`. It restores the three
  settings, so the app uses the uv and Python of the PC again.
- When a build already exists, Compilation Tools can replace it, keep a numbered copy, or cancel.
  The rebuild prompt highlights its heading and option numbers in orange. In the build preset menu, press `r`
  to choose what to do when a build already exists. The `h` and `r` shortcuts are listed on
  separate lines.
- Build replacement and missing WSL prerequisites are highlighted in orange. Clean compilation shows the
  exact output folder and asks before deleting it.
- Build completion highlights the Windows executable, Windows app folder, or Linux archive to share.
- `compilation/modifiable_presets.json` has the settings for all Windows or Linux builds and your own presets. It
  replaces `settings.json` and `linux_settings.json`, which keep working in existing apps. `presets.json` has
  the standard values and presets; yours are used instead of them.
- List standard or custom presets in `github_compilation_preset` in `developer_settings.py` to
  build and publish each one on GitHub Actions. The default is `[]`, which skips compilation and
  publishing build artifacts. Use a one-element list to build a single preset. Run Setup to update
  the compile workflow in existing apps.
- The Linux guide is now a section of the compilation README (`LINUX.md` is gone).
- Press `e` in the build preset picker to change a preset or add your own. It opens
  `compilation/modifiable_presets.json`, which starts with a copy of each preset. New apps already
  have this file. Both build menus list them, and the Linux picker shows only
  Linux-compatible choices.
- The compilation menu lists every build preset directly: single `.exe`, app folder and your own, then the Linux
  tools and the build settings. Enter builds the default preset. *release-build* builds the local Windows
  preset with `start_test` and `also_folder`. `compile-app`, `compilation-presets` and `validate-syntax` are still commands.
- The program name at the top of the developer menu and Setup appears a third faster.
- New apps build a single `.exe` without a console by default (`pyinstaller-exe`).
- **New preset names** say what they build: `pyinstaller-` or `nuitka-`, then `exe` or `folder`, then `-console` if it
  has one. The old names are gone from the template: `standalone` is `nuitka-folder-console`, `gui` is `nuitka-folder`,
  `onefile` is `nuitka-exe-console`, `onefile-gui` is `nuitka-exe`, `pyinstaller` is `pyinstaller-folder-console`,
  `pyinstaller-gui` is `pyinstaller-folder` and `pyinstaller-onefile-gui` is `pyinstaller-exe`. `small` (it saved almost
  nothing) and `development` (use `"unbuffered": true`) are removed. An existing app keeps the names in its own
  `presets.json`; if you copy the new file, change `preset` in your build settings too.
- The preset descriptions compare start and compile speed, and name the smallest builds and those with the fastest code.
- `nuitka-exe-optimized` and `nuitka-folder-optimized` replace `release` and `release-gui` and use `--lto=yes`. LTO also
  works with zig, the compiler Nuitka downloads. If a build with it fails, *compile-app* offers one without it.
- If the build output is missing PyApp's marker, the error shows which folder to rename before retrying.
  This step only needs repeating if the marker goes missing again.
  A missing custom PyInstaller splash image is reported before the app environment or previous build is touched.
- Failed developer tools return to the menu that launched them. Failed builds, tests and checks return to their
  preset or suite selection, so you can change the choice and try again.

## 1.1.0 - 2026-12-19

Replace `DONT_CHANGE`, and then:

1. If your `developer_settings.py` has `icon_symbol_size = 0.4`, change it to `0.6` (see below).
2. Optional: rename the Setup file to `Setup - run first and after folder move.cmd`. The old name keeps working.

To get the new icons, run `code/pyapp/icons/regenerate icons.cmd` and then Setup.

- **Changed meaning:** `icon_symbol_size` is now the share of the icon's width and height, not of its
  area. The new default is `0.6`; `0.63` keeps the old size. For another value, use its square root. Your
  existing icons only change when you regenerate them.
- **New name:** the Setup file is now `Setup - run first and after folder move.cmd` (before: `... after moving
  folder.cmd`). Messages just say "Setup", so they fit both names.
- All shortcut icons now share one style: the generator puts every symbol on the same dark tile, the Help
  symbol and your own `*_symbol.png` files included. It also centers and scales them. A symbol of yours
  that already has a background now gets the tile behind it; use one with a transparent background.
- New optional file `code/pyapp/icons/symbol_tile.png`: replace it to change the tile of all icons.
- New setting `icon_symbol_tile` (default `True`): `False` shows the symbols without a tile.
- New setting `icon_symbol_tile_fill` (default `0.9`): how much of the tile the symbol fills.
- The GitHub workflows for apps use the newest `setup-uv` and `upload-artifact`.
- VS Code no longer reports problems in the launcher's copies of your app files (only new apps get this;
  for an existing one copy `files.associations` from the template's `.vscode/settings.json`).

## 1.0.0 - 2026-12-18

First public release.
