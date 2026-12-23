"""Developer settings: the program's identity, Python and packages, logging, and what happens when it ends.

Most apps only need the Quick start section.
Relative paths start at this file unless a setting documents another base.

Settings marked [bootstrap] are also read by the Windows bootstrap before any Python
exists. Keep each of them on ONE line as a plain literal ("text", True, False):
no expressions, f-strings or line continuations.
"""

import os
from pathlib import Path


def _documents_folder() -> Path:
    """The Windows user's Documents folder, also when it was moved, e.g. to OneDrive."""
    if os.name == "nt":
        import winreg

        key = r"Software\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders"
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key) as folders:
                return Path(os.path.expandvars(winreg.QueryValueEx(folders, "Personal")[0]))
        except OSError:
            pass
    return Path.home() / "Documents"


# IMPORTANT:
# Start with program_name, python_version and packages. Keep main_script_path for code/main.py.
# Fold regions in VS Code to browse by topic. Developer Tools > Project > settings-diff
# shows your changes against the launcher defaults.

# region Quick start - app name, Python, packages and entry point

# --- Program ---
# Used for the shortcuts and window titles:
program_name = "Camaconda"
# Title of the app's terminal (window, Windows Terminal tab or browser tab), e.g. f"{program_name} (Terminal)"
# to tell it apart from the app's own windows, which show program_name (set_app_window_title):
terminal_title = f"{program_name}"
# The app's version, e.g. "1.2.0": shown below the name banner and on the splash screen, given to
# the app as APP_VERSION, and needed for check_for_app_updates. Raise it with each release.
# None: no version is shown.
app_version = "1.2.0"

# --- Saved data ---
# Where logs, crash logs, the GUI state and camera calibrations go. Camaconda has no user settings file.
#   "prompt_installed"  user_data_folder; the project folder for a run in which that cannot be written
#   "portable"          the project folder (GUI state and calibrations: generated/app-data/camaconda)
# Captures do not follow this setting: see CAPTURES_DIR in code/src/config.py.
# All modes: README.md, "Versioned user state".
user_state_mode = "prompt_installed"
# Fixed name of the app's launcher data, also if program_name changes:
user_state_id = "Camaconda"
# {documents} is the Windows user's Documents folder, also when it was moved, e.g. to OneDrive:
user_data_folder = "{documents}/{program_name}"

# --- Python and packages ---
# [bootstrap] Python version requested from uv:
#   ""        newest stable Python, chosen once and then kept (see dev tool "update-python")
#   "3.14"    any 3.14.x (uv picks the newest patch)
#   "3.14.6"  exactly that patch
#   "3.14t"   free-threaded build; any other uv request string such as "pypy@3.11" also works
#   "3.12-3.14", ">=3.12" or "3"   any version inside, a range in either order ("3.12-3.14.2" stops at 3.14.2);
#             like "", the Python chosen on the first start is kept while it is inside (see dev tool "update-python")
# Supported: every version uv can provide (Windows x64 currently 3.8.2 and newer).
# The launcher itself needs Python 3.8 or newer. Changing this later offers a migration menu.
python_version = "3.12"  # vendor camera SDK wheels (PySpin, ...) lag behind new Python versions

# Packages the app needs, one per line between the triple quotes, like a requirements.txt: PyPI names with optional
# version limits such as numpy>=2 or pillow==11.*; # comments and --hash options are fine.
# Only strings are accepted; use "" for no packages.
# The launcher installs exactly these, with the versions recorded in pyapp/generated/uv.lock (commit that file).
# A package removed here stays installed until you run the dev tool "sync".
# The dev tools "add", "remove" and "find-imports" edit this for you.
packages = """
PySide6-Essentials  # Camaconda uses no Qt add-on module (WebEngine, Charts, ...)
pyqtgraph
PyOpenGL<4  # 3D height map. The release build (Nuitka 4.4.4) stops with an error at PyOpenGL 4
numpy
scipy
numba
opencv-python
matplotlib
tifffile
pyserial
comtypes
"""
# A requirements file whose packages are installed in addition to "packages" (relative to this file), e.g.
# "..\\requirements.txt"; The launcher only reads it: the dev tools change "packages", so a package
# from this file is removed in the file itself. A package may not be in both places. "" to disable.
# An existing pyproject.toml: best let Setup (or the package-files dev tool) copy its dependencies and
# settings here once, so this file stays the only place to change them. To keep reading it instead,
# use "../../pyproject.toml", leave packages empty and edit [project].dependencies in that file.
requirements_path = ""

# --- Entry point, arguments and crash restarts ---
# The Python file the launcher runs. It must be inside the code folder, but not in code/pyapp.
# Imports start from its folder, like `python main.py`. The Edit Code shortcut follows it.
# The code folder is also on the import path, after the main script's folder.
main_script_path = "..\\main.py"

# String arguments passed to main.py:
main_args = []

# After the app crashed (an error, sys.exit(non-zero), a hard interpreter crash): start it again, the same
# way, up to this many times in a row (per start by hand); the report shows for 3 s, and the log notes it.
# 0 never. Not after Ctrl+C, Stop, a missing package or a launcher error.
restart_after_crash = 0

# endregion

# region Startup, multiple instances and sleep

# --- Started while already running ---
#   "allow"    start another instance
#   "focus"    bring the running instance's window to the front instead, also from the system tray
#              (offers a restart if it has no window)
#   "prevent"  do not start; a dialog offers to show the running instance
#   "replace"  stop the running instance(s), then start
#   "ask"      a dialog offers to show the running instance, open another one or restart
instance_policy = "ask"

# --- Startup ---
# Only for no-terminal starts: show a branded, animated splash during environment preparation and startup.
# No extra packages; skipped for minimized starts. Closes when the app's first window shows
# (or the app ends; at most 30 s after the app started).
# No-terminal starts show it for at least 0.5 s, in parallel with the app (no startup delay).
# Begins after the bootstrap has found Python; unavailable Tk is silently skipped.
show_splash_screen_for_no_terminal_start = True
# A line under the app name; each start shows the next one (in this order, repeating; remembered per PC
# in pyapp/generated). A long message wraps to up to three lines (roughly 110 characters). One that needs
# more ends with "...", and Setup and show_splash_screen.bat warn about it. Use [] for none.
splash_screen_messages = [
    "Double click on the power bar to reset max-seen-power indicator",
    "Ctrl+S: save a snapshot",
    "Ctrl+R: start or stop recording",
    "Ctrl+B: take a background",
    "Wheel: zoom, double-click: whole image",
    "Right-click a plot for its settings",
    "Drag a tab out to see panels side by side",
    "Ctrl+Alt+click: mark a dead pixel",
    "Odd beam shape? Use D4σ, not the fit",
    "\"?\" button in the bottom left lists all shortcuts",
    "Built with PyApp-Template launcher",
]
# Start automatically when this Windows user signs in. Run Setup to apply or remove the Startup shortcut.
start_with_windows = False
# Which launcher to use at sign-in: "no_terminal", "terminal" (configured conhost/WT), or "browser".
windows_startup_launch_mode = "no_terminal"
# Start with the window minimized. Without a terminal: the app's first window (later ones open normally).
start_minimized = False
# Maximize the window on start; takes precedence over start_minimized. Terminal: the native terminal or
# browser window. Without a terminal: the app's first window.
start_maximized = False

# While main.py runs, request protection against automatic idle sleep / display timeout.
# Both off: Windows power settings apply. Explicit Sleep, lid actions and policy still apply.
prevent_sleep = False
keep_display_awake = False

# --- Environment, working directory and timeouts ---
# Environment variables set for main.py, e.g. {"MY_SETTING": "1"}.
# PYTHON* variables have no effect on main.py itself, because it runs with -E.
main_environment = {}

# Ctrl+C / SIGINT: "interrupt" (normal KeyboardInterrupt), "ignore", or "confirm" (Windows Yes/No dialog).
# Stop/replacing a run still interrupts or terminates it. Explicit raise KeyboardInterrupt and
# handlers installed by the app itself are not suppressed. This does not block Ctrl+Break or Task Manager.
keyboard_interrupt_action = "interrupt"

# Working folder. True: keep the folder Windows starts the shortcut in; False: main script folder.
# Setup leaves "Start in" empty so it does not pin a moved shortcut to its old folder.
# Windows chooses the starting folder; True does not locate the .lnk file itself.
use_shortcut_start_folder = False
# Explicit working folder for main.py: absolute, or relative to this developer_settings.py.
# "" keeps use_shortcut_start_folder above. The folder must already exist; imports are unchanged.
working_directory = ""

# Stop shortcut and instance_policy "replace": seconds a running instance gets to close by itself
# (its windows receive a normal close request, a console app gets Ctrl+C) before it is terminated.
# With pyapp_api.on_shutdown_requested, this is also the time to acknowledge Stop before
# cleanup (up to 30 seconds extra). 0 terminates immediately and skips cleanup.
stop_timeout_seconds: float = 3

# Longest run in seconds; then it is stopped without cooperative cleanup, like the Stop
# shortcut (asked to close, terminated after stop_timeout_seconds) and the run counts as a failure:
# crash log, failure sound and notification. For unattended runs that must not hang forever.
# None: no limit.
execution_timeout_seconds = None

# Optional non-interactive cleanup script after a detected hard interpreter crash. "" disables it.
# Absolute, or relative to this file; runs once in a fresh managed Python with the app's working
# folder/environment. Its stdout/stderr go to a separate .recovery.log; normal crash reporting stays.
# May point to main.py to rerun it once. Receives main_args + launch arguments + a final "crashed".
# The recovery is noninteractive and unwrapped; its own crash is never recovered. An inherited
# marker also prevents recovery if it invokes the launcher. Use the launcher for a normal later run.
after_interpreter_crash_script = ""

# endregion

# region GitHub, updates, Git hooks and tests

# --- Repository and feedback ---
# Let the people using the app send you a crash: the crash window offers to copy the report, and with
# problem_reports to open a prefilled issue on github_repository. Variable values are never included;
# paths and the error message are, so the user sees the text before sending it.
crash_report_copy_button = True
# The app's repository, for problem reports, feature requests and update checks:
#   ""              the GitHub repository of this folder's git remote "origin", found by itself (a copy
#                   without git, e.g. from a zip, has none: then write the repository here)
#   "you/your-app"  that GitHub repository, with the forms in .github/ISSUE_TEMPLATE (bug, feature)
#   "https://..."   any other issue form; the report goes into its title and body (no update checks)
github_repository = "FlorianLindinger/Camaconda"
# Let the people using the app open a prefilled problem report / feature request on github_repository:
# the crash window, the jump list entries, pyapp_api.report_issue and code/pyapp/bugs_and_feature_requests.
# False: they are left out.
problem_reports = True
feature_requests = True

# --- Problem reports ---
# How many of the app's last printed lines pyapp_api.report_issue() can include, cleaned of secrets and
# personal data. Kept in memory only (at most 1000 characters per line), also when logs are off. 0: none.
issue_log_lines = 300

# --- Updates ---
# Tell you in Setup and the developer menu when a newer launcher (PyApp-Template release) exists.
# Asks GitHub at most once a day; never updates anything by itself. Off by default: it contacts GitHub.
check_for_launcher_updates = False
# Tell the people using the app when a newer release of it is on github_repository: its latest release
# tag (e.g. "v1.3.0") is compared with app_version; a Windows notification (a click opens the release
# page) once per new version. Asks GitHub at most once a day, in the background; installs nothing by
# itself. Also for the jump list's "check_for_updates" and "change_version". Only with a GitHub repository and app_version.
check_for_app_updates = True
# Shipped files that an update of the app must not replace (dev tool "update-app", also in "Check for
# updates"), relative to the project folder. Files the app does not ship are always kept.
keep_on_update = []

# --- GitHub Actions, Git hooks and tests ---
# GitHub Actions for this app; Setup creates or removes their files in .github/workflows (not in
# PyApp-Template itself, which tests with its own):
#   "leaks-main" / "leaks-all": check for secrets and personal data on pushes and PRs
#   "checks-main" / "checks-all": run Ruff, Pyrefly and app tests on pushes, PRs and merge queues
#     (skipped when they already passed with the same files; .md and .rst files do not count).
#     Use -main to target main, or -all for any branch. Both can also run by hand.
#   "compile-main" / "compile-all" are opt-in: build and attest the Windows app on pushed v* tags,
#     publish it on the tag's release, or run the build by hand. With -main, tagged commits
#     must be in main's history, and manual branch runs are allowed only on main.
# Choose one option per workflow. "leaks", "checks" and "compile" keep their original behavior
# (equivalent to "leaks-main", "checks-main" and "compile-all").
github_actions = ["leaks-all", "checks-all"]

# Windows presets used by the Camaconda GitHub build workflow.
github_compilation_preset = ["custom-nuitka-exe-console"]

# Git hooks for this app's repository; Setup points Git at them (core.hooksPath), when this folder
# is a Git repository:
#   "leaks"   before each commit: look for secrets and personal data in the staged changes
#   "ruff"    before each commit: Ruff lint and format check of the staged app files
#   "pyrefly" before each commit: Pyrefly errors (not warnings) in the app's files, with the app's
#             environment; errors listed in pyrefly-baseline.json in the project folder do not block
#   "tests"   before each push: the app's tests (like the dev tool run-tests)
# Your own hooks go in code/git_hooks (e.g. code/git_hooks/pre-commit); they run after these.
# An empty list turns off these checks. Configure test_runs separately below.
git_hooks = ["leaks", "ruff", "pyrefly"]

# Which app tests run automatically. Leave empty to keep the git_hooks "tests" behavior and
# the usual CI run. Example: {"commit": None, "push": "smoke", "push_main": "all",
# "github_actions": "all"}. Optional "commit_main" overrides "commit" on main. "push_main"
# applies to main and tags. "scheduled" adds a weekly GitHub workflow. Run Setup after changes.
# Suites: "smoke", "standard" (no slow tests), "slow", "all" (includes slow), None (off).
# Named suites exclude manual tests unless requested. Use @pytest.mark.smoke, .slow or
# .manual, or name unittest methods test_smoke_..., test_slow_... or test_manual_....
test_runs = {
    "commit": None,
    "push": "smoke",
    "push_main": "all",
    "github_actions": "all",
}

# How many app tests run at the same time, with pytest only; 1 runs them one after another. This also
# applies to GitHub Actions, whose slower PCs gain less. Tests that share files, hardware or exact
# timing (often GUI tests) can fail in parallel, so try it first: dev run-tests --workers 4
app_test_workers = 1

# --- App checks ---
# Extra folders to skip for Ruff and Pyrefly in local app checks and GitHub Actions.
# Paths are relative to the repository root, for example ["code/vendor", "code/tests/fixtures"].
app_check_exclude_folders = []

# endregion

# region Shortcuts, jump list and project files

# --- Shortcuts ---
# Which shortcuts Setup creates and their names; "" for no such shortcut. Run Setup after a change.
# Three also need a setting below: Settings user_settings_path, Folder open_folder_path and Help help_url_or_path.
# The one named program_name is the app's main shortcut. For an app that normally starts without a
# terminal: program_name for no_terminal, f"{program_name} (Debug)" or "" for terminal and "" for browser.
# <folder> in a name: the last folder of open_folder_path, capitalized ("..\\..\\captures" -> "Captures").
terminal_shortcut_name = f"{program_name} (with Terminal)"
no_terminal_shortcut_name = f"{program_name}"
browser_terminal_shortcut_name = ""
open_settings_shortcut_name = ""
stop_shortcut_name = ""
open_log_folder_shortcut_name = ""
open_crash_log_folder_shortcut_name = ""
open_code_shortcut_name = ""
open_folder_shortcut_name = f"{program_name} (Captures)"
open_help_shortcut_name = f"{program_name} (Help)"
# Size of the symbol in the corner of the other shortcuts' icons and of the terminal's success and
# failure icons, tile included: the share of the icon's width and height, more than 0 and at most 1.
# Run "regenerate icons.cmd" and Setup to apply:
icon_symbol_size = 0.6
# Put these symbols on a tile, so they stand out and share one style. The tile is icons/symbol_tile.png,
# which you can replace. False shows the symbols alone. Run "regenerate icons.cmd" and Setup to apply:
icon_symbol_tile = True
# How much of the tile's width or height the symbol fills, more than 0 and at most 1 (1 = up to the edge).
# Run "regenerate icons.cmd" and Setup to apply:
icon_symbol_tile_fill = 0.9

# --- Settings file and shortcut locations ---
# File that the Settings shortcut opens, for the people using the app (any file type; "" to disable).
# This does not change Python imports or sys.path. Keep importable Python settings beside your app.
# The shortcut follows a changed path; run Setup only after switching it on or off (""):
user_settings_path = ""
# Folder that the Folder shortcut opens, e.g. where the app saves captures or exports, relative to
# this file, such as "..\\..\\captures"; created on the first click. "" to disable.
# The shortcut follows a changed path; run Setup only after switching it on or off (""):
# Camaconda saves captures there (CAPTURES_DIR in code/src/config.py). This setting has no {documents}, so
# _documents_folder at the top of this file looks the folder up:
open_folder_path = str(_documents_folder() / program_name)
# Help that the Help shortcut and the taskbar menu's "help" entry open:
#   a web address, such as "https://github.com/you/your-app#readme"
#   a file relative to this file, such as "..\\..\\HELP.md", or with its full path, such as "C:\\Docs\\HELP.pdf"
#     (opened with its usual program)
# "" or a missing file leaves both out. Run Setup to apply:
help_url_or_path = ""

# The project folder always gets all enabled shortcuts. Setup removes earlier ones that are no longer wanted.
# Start Menu: a folder named after program_name with all enabled shortcuts, the ones that start the app first:
start_menu_shortcuts = True
# Desktop: a list of "terminal", "no_terminal", "browser_terminal", "stop", "settings", "logs", "crash_logs", "open_code", "folder", "help". Example: ["no_terminal"]
desktop_shortcuts = ["no_terminal","folder"]

# Taskbar right-click menu, in dictionary order. Use "on" or "off" for menu actions.
# Shortcut entries also accept "auto" to follow the shortcut setting. "on" shows an available
# action even without a named shortcut. Report and feature-request entries require their switches and
# github_repository. The entries check_for_updates and change_version (another release, newer or older)
# require check_for_app_updates, app_version (shown in the title) and a GitHub repository. Help requires help_url_or_path.
# Minimize to tray and Always on top apply to desktop windows. Restart uses this button's mode.
# Each button's own launch mode is supplied by Windows below the menu. Keep the other launch modes
# last to group them with it. For each separator, use a unique key like "SEPARATOR_1".
# "auto" and "on" both keep a separator only between groups, collapsing adjacent ones after
# unavailable entries are skipped. Use {} to clear the menu. Run Setup to apply.
taskbar_jump_list = {
    "settings": "off",
    "open_code": "off",
    "logs": "off",
    "crash_logs": "off",
    "project_folder": "on",
    "folder": "on",
    "SEPARATOR_1": "auto",
    "minimize_to_tray": "off",
    "always_on_top": "on",
    "SEPARATOR_2": "auto",
    "help": "on",
    "report_problem": "on",
    "request_feature": "on",
    "check_for_updates": "on",
    "change_version": "on",
    "SEPARATOR_3": "auto",
    "restart": "off",
    "stop": "off",
    "SEPARATOR_4": "auto",
    "terminal": "off",
    "no_terminal": "auto",
    "browser_terminal": "auto",
}

# --- Batch shortcuts ---
# Setup also creates matching .cmd entry points in root/batch_shortcuts (same enabled shortcuts).
# Start batches append their command-line arguments to main_args. No-terminal batches wait
# for startup acknowledgement; they can briefly show their calling console. Run Setup to apply.
generate_batch_shortcuts_for_args_launch = False

# --- Taskbar jump list titles ---
# Titles by entry. "" or an omitted label uses the shortcut name without program_name when
# available, e.g. "Settings" from "<program_name> (Settings)". Labels support <folder>.
jump_list_labels = {
    "terminal": "Start with terminal",
    "no_terminal": "Start without terminal",
    "browser_terminal": "Start in browser",
    "project_folder": "Open project folder",
    "minimize_to_tray": "Minimize to tray",
    "always_on_top": "Always on top (on/off)",
    "restart": "Restart",
    "stop": "Stop",
    "help": "Help",
    "report_problem": "Report a problem",
    "request_feature": "Request a feature",
    "check_for_updates": "Check for updates",
    "change_version": "Change version",
}

# --- Hidden files in the project folder ---
# Windows hidden attribute for files and folders directly in the project root: True hides, False
# unhides. Applied by Setup and at every start. The names must refer to direct children of the root.
hide_root_items = {
    ".github": True,
    ".vscode": True,
    ".gitignore": True,
    ".gitattributes": True,
    "AGENTS.md": True,
    "pyproject.toml": True,
}

# endregion

# region Logging, crash files and tracebacks

# --- Logging and prints ---
# Write a log file into the folder "logs" (see user_state_mode). Logging turns stdout/stderr into pipes,
# so turn the terminal one off if the app needs a real console (TTY):
enable_log_for_terminal_start = True
# Without a terminal, the log is the only place where prints end up:
enable_log_for_no_terminal_start = True
# False: the log is removed when the app printed nothing and ended successfully. True: it stays and tells
# when the app ran, and for how long.
keep_log_without_prints = False

# Text added before each print and input in the window. Accepts strftime codes, e.g. "%H:%M:%S | " or
# "%y-%m-%d %H:%M:%S | " (with the date as 2-digit year-month-day). "" to disable.
print_prefix = ""
input_prefix = ""

# --- Log files ---
# Accepts strftime codes, e.g. "log_%Y-%m-%d_%H-%M-%S.txt". "" to disable.
log_file_name = "log_%y-%m-%d_%H-%M.txt"

# --- Crash logs ---
# A text file with the error report, written after every failure and after Ctrl+C. It also has everything the app printed, if logging is on.
enable_crash_log = True
# Accepts strftime codes, e.g. "crash_log_%Y-%m-%d_%H-%M-%S.txt". "" to disable.
crash_log_file_name = "crash_log_%y-%m-%d_%H-%M.txt"

# --- Log formatting ---
# Text added before each print and input in the log file (same format as print_prefix):
log_print_prefix = "%y-%m-%d %H:%M | "
log_input_prefix = ""
# Text added at the end of each printed line and after each input prompt in the log file:
log_print_postfix = ""
log_input_postfix = ""

# --- Error reports ---
# In Windows Terminal, a click on a frame's "path:line" in a crash report opens that line in:
#   "vscode", "cursor" or "pycharm"   that editor (it must be installed; other terminals show plain text)
#   ""                                no links
traceback_link_editor = "vscode"

# endregion

# region Exit actions, sounds and notifications

# --- When the program ends ---
# success            end of file, sys.exit(0) or sys.exit(), also os._exit(0) (it skips the launcher's report)
# failure            anything that went wrong: an unhandled exception (including SyntaxError and missing packages),
#                    sys.exit(non-zero), a Python interpreter crash (where even try/except fails, e.g. an access
#                    violation or os.abort()), the program ending unexpectedly without a report (e.g. os._exit(1)), or a launcher error
# keyboard_interrupt the user pressed Ctrl+C

# Close the window right away (False: it stays open until Enter is pressed):
close_after_success = True
close_after_failure = False
close_after_keyboard_interrupt = False

# Play the default Windows sound:
play_sound_after_success = False
play_sound_after_failure = True

# --- Open logs and choose sounds ---
# Open the normal log file:
open_log_file_after_success = False
open_log_file_after_failure = False
open_log_file_after_keyboard_interrupt = False

# Open the crash log (Ctrl+C does not count):
open_crash_log_after_failure = False

# Sound files; relative paths start at this file, %WINDIR% and other environment variables expand.
# "" means no sound. The play_sound_after_* switches (MEDIUM) still choose when it plays.
sound_after_success = r"%WINDIR%\Media\notify.wav"
sound_after_failure = r"%WINDIR%\Media\Windows Critical Stop.wav"

# --- Windows desktop notifications ---
# Independent of close_after_* and the browser's own switches.
# Requires Windows PowerShell and an enabled Start Menu start shortcut (run Setup after changing shortcuts).
# Windows notification settings / Do not disturb can suppress the banner. No extra notification sound.
# Clicking it opens the crash log (or the log); buttons open each. A new one replaces the previous one.
windows_notification_on_success = False
windows_notification_on_failure = False

# --- Windows notification texts ---
# Use f-strings here for program_name. Only details known at exit are substituted later:
# {outcome}, {message}, {log_path}, {crash_log_path}. Other braces stay literal.
# The title and message are plain text; quotes, &, < and non-ASCII characters are safe.
windows_notification_title = f"{program_name}"
windows_notification_message_on_success = f"{program_name} finished successfully."
windows_notification_message_on_failure = "{message}"

# --- Window titles when the program ends ---
# Completion titles are evaluated here; use f-strings to include program_name.
title_after_success = f"[Finished] {program_name}"
title_after_failure = f"[Failure] {program_name}"
title_after_keyboard_interrupt = f"[KeyboardInterrupt] {program_name}"

# endregion

# region App windows, tray and taskbar

# --- App windows ---
# Give the app's own windows the project icon (icons/icon.ico) while they show their GUI framework's
# default (e.g. Tk's feather, the Python icon, or none). Works for any framework; an icon the app sets
# itself is kept. Also with a terminal, for the app's GUI windows.
set_app_window_icon = True
# Give them program_name as title while they show a default one ("tk", "python", "pygame window", or none).
# A title the app sets itself is kept.
set_app_window_title = True
# Open the app's first window where, and as large as, it was when the app last closed (remembered per PC).
remember_app_window_placement = True
# The X of the app's first window (and Alt+F4) hides it into the system tray instead of closing the app;
# its tray icon restores it, the tray's Stop and the Stop shortcut still end it (any framework; pyapp_api.close_to_tray()).
close_app_window_to_tray = False
# Keep the app's windows above other windows (any framework: Tk, Qt, wx, pygame, ...); always_on_top does
# the same for the classic terminal. The jump list's "always_on_top" switches the app's windows, or the
# terminal if there are none; its last choice for each is remembered on this PC and wins over these settings:
app_window_always_on_top = False
# Title bar of the app's windows: "dark", "light", "windows" (follows Windows' app mode), or "" to leave it.
app_window_title_bar = "dark"

# --- System tray ---
# The Windows notification that explains the tray icon when a window is hidden into the tray (the jump
# list's "Minimize to tray" and close_app_window_to_tray), until the window was restored from the tray once.
# False hides it silently.
notify_when_hidden_in_tray = True

# --- Bringing the window forward ---
# Restore the classic console/browser terminal on the app's first print/error output (once).
# Hidden starts stay hidden; native Windows Terminal focus is unsupported. Windows may restrict focus.
bring_to_front_on_first_print = False
# Restore and bring the classic console/browser terminal forward when it stays open:
# These do not override close_after_*; native Windows Terminal focus is unsupported.
# Ctrl+C does not request foreground attention.
bring_to_front_after_success = False
bring_to_front_after_failure = True

# --- Taskbar status (native conhost / dedicated Windows Terminal window) ---
# Show Windows' moving, indeterminate progress indicator while the program runs.
# This is activity, not a percentage; it is cleared/replaced when the app ends.
# Without a terminal it goes on the app's own windows, each once when it appears.
have_running_animation_in_taskbar = False

# A steady green (success) or red (failure) indicator, while the completion window stays open:
highlight_on_success = False
highlight_on_failure = False
# Request Windows' attention flashing until the window is activated; does not take focus:
taskbar_flash_on_success = False
taskbar_flash_on_failure = False

# endregion

# region Terminal, browser and keyboard controls

# --- Terminal host ---
# True:  classic console (conhost.exe). No tabs, looks more like an app, but text rendering and zoom are worse.
# False: Windows Terminal (wt.exe). Tabs, better text rendering and zoom.
#        Falls back to the classic console with a warning if Windows Terminal is not installed.
use_classic_terminal = True

# --- Banner ---
# The program name in large ASCII-art letters at the start of the app's terminal (not without one), and
# at the top of the Setup and dev tools windows and while Python or the packages are being installed.
# Never twice in the same window. False leaves it out everywhere.
show_program_name_banner = True

# --- Terminal colors ---
# Background color: 0=Black,1=Blue,2=Green,3=Aqua,4=Red,5=Purple,6=Yellow,7=White,8=Gray,9=LightBlue. "" for default:
terminal_bg_color = "0"
# Text color: A=LightGreen,B=LightAqua,C=LightRed,D=LightPurple,E=LightYellow,F=BrightWhite. "" for default:
terminal_text_color = "F"

# --- Terminal output ---
# Wrap long output lines (conhost and WT). False uses Windows native no-wrap mode:
# characters at the right edge may be overwritten; this does not add horizontal scrolling.
# Browser: default for its live Wrap lines switch; off uses horizontal scrolling up to
# 1,000 columns. The browser remembers a user override. Log files keep the full output.
wrap_terminal_output = True

# Text added at the end of each printed line and after each input prompt (same format), e.g. " (%H:%M:%S)" or
# " (%y-%m-%d %H:%M:%S)". "" for none.
print_postfix = " (%d.%m. %H:%M:%S)"
input_postfix = ""

# --- Browser terminal ---
# The browser terminal shortcut (browser_terminal_shortcut_name) shows the console as a terminal in a new tab of your
# default browser instead, with the same input, Ctrl+C, colors and titles: sharp text, zoom with Ctrl+wheel or
# Ctrl+/-, clickable links, copy and paste like Windows Terminal. By default, closing the tab ends the program
# (see confirm_on_close). Needs Windows 10 1809 or newer.
# Its address stays the same, so it can be bookmarked (works while the program runs); Setup shows it.
#   ""  automatic: http://<program name>.localhost:<port of this project folder>/<key>/
#   e.g. "http://my-app.localhost:8765" or "http://127.0.0.1:8765" (the key is added; it is kept per PC
#   in pyapp/generated and never committed). Setup also registers the start link <program name>://start,
#   which starts the program in the browser terminal, e.g. from a bookmark.
browser_terminal_address = ""

# --- Windows Terminal only (use_classic_terminal = False) ---
# Tab bar color, e.g. "#3B78FF". "" for Windows default.
windows_terminal_tab_color = "#3B78FF"

# --- Native window controls ---
# Native terminal window (conhost and Windows Terminal); browser windows are left alone.
# Alpha affects the entire window, including text: 1 = opaque, 0.8 = 80% opaque; 0 < value <= 1.
# None preserves the host's default opacity.
terminal_opacity = None
# Keep the native terminal above other windows (does not repeatedly take keyboard focus);
# app_window_always_on_top does the same for the app's own windows.
always_on_top = False
# Classic conhost only; Windows may disable a single button rather than hide it.
# Windows Terminal draws its own caption buttons, so these do not apply there.
hide_minimize_button = False
hide_maximize_button = False
# Permit the corresponding system-menu commands and caption actions (classic conhost only):
allow_minimize = True
allow_maximize = True

# --- Closing a running terminal or tab ---
# Closing a terminal/tab while the program runs:
#   "close"   end the program as usual (all hosts)
#   "block"   disable the classic console's Close command (conhost only; Stop still works)
#   "prompt"  browser's leave-page confirmation (browser only; requires interaction with the page)
#   "hide"    close the browser tab but keep running; reopen its address to reconnect (browser only)
# Unsupported close modes fail before starting. Browser prompts also apply to reload/navigation;
# browsers may suppress them. Native console close notifications cannot cancel a close.
# This does not change close_after_* at program completion, Ctrl+C, Stop or Task Manager.
confirm_on_close = "close"

# endregion

# region Advanced installation - package sources, Python and uv

# --- More package sources ---
# Additional [dependency-groups] or [project.optional-dependencies] names from the pyproject.toml
# that requirements_path names.
# Leave empty for only the main dependencies or when using a plain requirements file.
dependency_groups = []
# Package indexes besides PyPI, for packages that are not on PyPI (e.g. a company index), as
# "name=url" (or just the url); uv looks in them first, in this order. Never put a password or
# token in the url: this file is shared. Set UV_INDEX_<NAME>_USERNAME and UV_INDEX_<NAME>_PASSWORD
# in your Windows user environment instead (NAME in capitals, "-" as "_").
#   []                                             only PyPI
#   ["mycorp=https://pkgs.example.com/simple"]     mycorp first, then PyPI
package_indexes = []

# --- Where uv and Python come from ---
# The dev tool "make-self-contained" sets these three to "local" and puts uv, Python and all packages into
# code/pyapp/generated: the folder then runs on other PCs without internet or installing anything.
# More uv settings: see "uv" further down.
# [bootstrap] Where the app's Python comes from:
#   "local"    uv installs it inside this project (code/pyapp/generated/pythons).
#   "uv_user"  uv installs it in its per-user folder, shared by projects.
#   "system"   a Python already installed on this PC, e.g. by your IT department. Nothing is downloaded.
python_source = "uv_user"
# [bootstrap] Which uv to use when both a global (on PATH) and a local (code/pyapp/generated/uv) uv exist: "global" | "local"
uv_prefer = "global"
# [bootstrap] Where uv is installed when none is found: "global" (for your Windows user, added to your user PATH) | "local" | "never"
uv_install_if_missing = "global"

# --- uv ---
# uv_prefer and uv_install_if_missing: see "Where uv and Python come from" above.
# [bootstrap] uv_version: "" for the latest, an exact version like "0.11.32", or a range like ">=0.9,<1"
#   A global uv that does not satisfy uv_version is not changed; a local uv is installed instead.
#   If that uv cannot provide python_version, the newest uv is downloaded to %LOCALAPPDATA%\PyApp-Template\uv and used
#   from then on. It is not put on PATH, so your global uv stays the default. uv_install_if_missing = "never" or an exact
#   uv_version turns this off.
uv_version = ""

# [bootstrap] For python_source = "uv_user": also register the Python in Windows (py launcher) and put python3.x.exe on PATH:
register_python_globally = True

# [bootstrap] uv download cache: "global" (uv's per-user cache, or your UV_CACHE_DIR if set) or "local" (code/pyapp/generated/uv-cache, grows over time):
uv_cache = "global"

# [bootstrap] Use Windows' certificate store for downloads (needed behind some company proxies):
use_system_certificates = False

# endregion

# ========================================

# open this file if someone runs it directly (e.g. double-clicks it in Explorer) instead of running the launcher:
if __name__ == "__main__":
    import os
    import shutil
    import subprocess

    # VS Code if it is on PATH, otherwise Notepad. "code" is a .cmd file, so the command is one quoted string.
    editor = shutil.which("code") or "notepad.exe"
    subprocess.Popen(f'"{editor}" "{os.path.abspath(__file__)}"')
