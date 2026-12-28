"""Developer settings: the app's name, Python, packages, windows, logs, and what happens when it ends.

Most apps only need the first region, Quick start. Fold the regions in VS Code to browse by topic;
the defaults of the "Fine-tuning" ones fit most apps.

- Relative paths start at this file unless a setting says otherwise.
- "More: MANUAL.md" means the part "Setting details" of MANUAL.md, next to this file.
- [bootstrap] settings are also read before any Python exists. Keep each on ONE line as a plain
  literal ("text", True, False): no expressions, f-strings or line continuations.
- Developer Tools > Project > settings-diff shows your changes against the defaults.
"""

# fmt:off
# ruff: noqa: I001,UP006,UP007,UP035,UP045,S603,PTH100,RUF100
# For backward compatibility down to Python 3.8:
from __future__ import annotations
from typing import Dict, List, Optional
# fmt:on
# ==================================================================

# region Quick start - app name, version, Python, packages and main script

# --- Program ---
# Used for the shortcuts and window titles:
program_name = "PyApp-Template"
# The app's version, e.g. "1.2.0": shown at the start, given to the app as APP_VERSION and needed for
# check_for_app_updates. Raise it with each release. None: no version is shown.
app_version: Optional[str] = None

# --- Python and packages ---
# [bootstrap] "3.14" (its newest patch), "3.14.6" (exactly that one), a range such as "3.12-3.14" or ">=3.12",
# or "" for the newest stable Python, chosen once and then kept. A later change offers a migration menu.
# More: MANUAL.md.
python_version = "3.14"
# Packages the app needs, one per line like in a requirements.txt, e.g. numpy>=2 or pillow==11.*; "" for none.
# Their exact versions are kept in pyapp/generated/uv.lock (commit that file). The dev tools "add", "remove" and
# "find-imports" edit this for you. A package removed by hand stays installed until you run the dev tool "sync".
packages = """

# Copy-paste needed packages here

"""

# --- Main script ---
# The Python file the launcher runs: inside the code folder, but not in code/pyapp.
# Imports start from its folder, like `python main.py`, then from the code folder.
main_script_path = "..\\main.py"

# endregion

# region Saved settings and user data

# --- Saved settings ---
# App profile ID, turned into a lowercase, Windows-safe folder name.
# Use a fixed ID before renaming a released app. Empty disables user state.
user_state_id: str = f"{program_name}"
# Where user settings, logs, crash logs and the GUI profile are: installed is user_data_folder,
# portable the project folder.
#   "prompt_installed" / "prompt_portable"   prefer that one, but ask if both copies differ
#   "prefer_installed" / "prefer_portable"   prefer that one without asking
#   "installed" / "portable"                 only that one; the others fall back if it cannot be written
user_state_mode: str = "prompt_installed"
# Installed data folder. {documents} is the user's Windows Documents folder and {program_name} a filename-safe
# app name. Relative paths such as "My Apps/Data" start in Documents.
user_data_folder: str = "{documents}/{program_name}"

# endregion

# region Startup, multiple instances and sleep

# --- Started while already running ---
#   "allow"    start another instance
#   "focus"    show the running instance's window instead (offers a restart if it has none)
#   "prevent"  do not start; a dialog offers to show the running instance
#   "replace"  stop the running instance(s), then start
#   "ask"      a dialog offers to show the running instance, open another one or restart
instance_policy = "allow"

# --- Startup ---
# Show an animated splash until the app's first window appears. Only for starts without a terminal that are not
# minimized; it does not delay the app. More: MANUAL.md.
show_splash_screen_for_no_terminal_start = True
# A line under the app name on the splash; each start shows the next one, wrapped to at most three lines
# (roughly 110 characters). [] for none.
splash_screen_messages = [
    "Built with PyApp-Template launcher",
]
# Start automatically when this Windows user signs in. Run Setup to apply.
start_with_windows = False
# How to start at sign-in: "no_terminal", "terminal" or "browser".
windows_startup_launch_mode = "terminal"
# How the window starts: "normal", "minimized" or "maximized". Without a terminal, this is for the app's first window.
start_window = "normal"

# --- Sleep ---
# While main.py runs, prevent automatic idle sleep / display timeout.
# Explicit Sleep, lid actions and company policies still apply.
prevent_sleep = False
keep_display_awake = False

# endregion

# region GitHub, updates and Git hooks

# --- Repository and feedback ---
# The app's repository, for problem reports, feature requests and update checks:
#   ""              the GitHub repository of this folder's git remote "origin" (a copy from a ZIP has none)
#   "you/your-app"  that GitHub repository, with the forms in .github/ISSUE_TEMPLATE
#   "https://..."   any other issue form; the report goes into its title and body (no update checks)
github_repository = ""
# Let the people using the app open a prefilled problem report / feature request on github_repository, for example
# from the crash window and the jump list. False: they are left out.
problem_reports = True
feature_requests = True

# --- Updates ---
# Notify the people using the app once when github_repository has a newer release than app_version. Asks GitHub at
# most once a day and installs nothing by itself. Needs a GitHub repository and app_version. More: MANUAL.md.
check_for_app_updates = True
# Files and folders of the app that an app update must not replace, relative to the project folder, e.g.
# ["code/presets", "code/calibration*.json"]. Files the app does not ship are always kept.
keep_on_update: List[str] = []

# --- GitHub Actions and Git hooks ---
# Workflows that Setup creates in .github/workflows. -main is for the main branch, -all for any branch:
#   "leaks-main" / "leaks-all"      look for secrets and personal data
#   "checks-main" / "checks-all"    run Ruff, Pyrefly and the app tests
#   "compile-main" / "compile-all"  build the Windows app on v* tags and publish it on the tag's release
#   "updates-monthly"               list newer package versions in one GitHub issue; changes no packages
# More: MANUAL.md.
github_actions: List[str] = ["leaks-main", "checks-main"]
# Presets for "compile-...", in this order, from compilation/presets.json or modifiable_presets.json. [] builds nothing.
github_compilation_preset: List[str] = []
# Checks before each commit or push; Setup switches them on. [] for none. Your own hooks go in code/git_hooks.
#   "leaks"    commit: secrets and personal data in the staged changes
#   "ruff"     commit: Ruff lint and format of the staged app files
#   "pyrefly"  commit: Pyrefly errors in the app's files, except those in pyrefly-baseline.json
#   "tests"    push: the app's tests; test_runs (Fine-tuning: tests) chooses which ones
git_hooks: List[str] = ["leaks"]

# endregion

# region Shortcuts

# --- Shortcuts ---
# Names of the shortcuts Setup creates; "" for no such shortcut. Run Setup after a change.
# The one named program_name is the app's main shortcut. <folder> is the last folder of open_folder_path.
# Settings, Folder and Help also need their path below. More: MANUAL.md.
terminal_shortcut_name = f"{program_name}"
no_terminal_shortcut_name = f"{program_name} (No-Terminal)"
browser_terminal_shortcut_name = f"{program_name} (Browser)"
open_settings_shortcut_name = f"{program_name} (Settings)"
stop_shortcut_name = f"{program_name} (STOP)"
open_log_folder_shortcut_name = f"{program_name} (Logs)"
open_crash_log_folder_shortcut_name = f"{program_name} (Crash-Logs)"
open_code_shortcut_name = f"{program_name} (Edit-Code)"
open_folder_shortcut_name = f"{program_name} (<folder>)"
open_help_shortcut_name = f"{program_name} (Help)"

# --- What the Settings, Folder and Help shortcuts open ---
# Editable portable settings file of any type; the installed copy is in user_data_folder. Setup creates a missing
# settings.py from default_settings.py. "" disables the shortcut; run Setup after switching it on or off.
user_settings_path = "..\\settings.py"
# Folder with the app's files, such as "..\\..\\captures" or "{documents}/{program_name}"; created on the first
# click. "" disables the shortcut; run Setup after switching it on or off.
open_folder_path = ""
# Help page or file, also for the taskbar menu: "https://github.com/you/your-app#readme", "..\\..\\HELP.md" or a full
# path. "" or a missing file leaves both out. Run Setup to apply.
help_url_or_path = ""

# --- Shortcut locations ---
# The project folder always gets all enabled shortcuts.
# Start Menu: a folder named after program_name with all enabled shortcuts:
start_menu_shortcuts = True
# Desktop, e.g. ["no_terminal"]: "terminal", "no_terminal", "browser_terminal", "stop", "settings", "logs",
# "crash_logs", "open_code", "folder", "help".
desktop_shortcuts: List[str] = []

# endregion

# region Logging and crash files

# --- Logging and prints ---
# Write a log file into the folder "logs" (in user_data_folder; in portable mode in the project folder).
# Turn the terminal one off if the app needs a real console (TTY), because logging turns stdout/stderr into pipes:
enable_log_for_terminal_start = True
# Without a terminal, the log is the only place where prints end up:
enable_log_for_no_terminal_start = True
# Text added before each print and input in the window. Accepts strftime codes, e.g. "%H:%M:%S | " or
# "%y-%m-%d %H:%M:%S | ". "" for none.
print_prefix = ""
input_prefix = ""

# --- Crash logs ---
# Write the error report into the folder "crash logs" (next to "logs") after every failure and after Ctrl+C.
# It also has everything the app printed, if logging is on.
enable_crash_log = True

# endregion

# region Exit actions - close, sound, notification

# --- When the program ends ---
# What to do after success, failure (any error or crash) and Ctrl+C, e.g. ["sound", "notify"]; [] for none:
#   "close"           close the window right away (otherwise it stays open until Enter is pressed)
#   "sound"           play sound_after_success / sound_after_failure
#   "notify"          show a Windows notification; a click opens the crash log (or the log)
#   "flash"           flash the taskbar button until the window is activated
#   "highlight"       color the taskbar button green or red while the window stays open
#   "to_front"        bring the classic console/browser terminal forward, if it stays open
#   "open_log"        open the log file
#   "open_crash_log"  open the crash log (on_failure only)
# on_ctrl_c takes only "close" and "open_log". More: MANUAL.md.
on_success = ["close"]
on_failure = ["sound", "to_front"]
on_ctrl_c: List[str] = []

# endregion

# region App windows and terminal

# --- App windows ---
# The X of the app's first window (and Alt+F4) hides it in the system tray instead of closing the app.
# Its tray icon restores it; Stop still ends the app.
close_app_window_to_tray = False
# Keep the app's windows above other windows; always_on_top does the same for the terminal. The jump list's
# "always_on_top" switches it too, and its last choice on this PC wins over these settings.
app_window_always_on_top = False
# Title bar of the app's windows: "dark", "light", "windows" (follows Windows' app mode), or "" to leave it.
app_window_title_bar = "dark"

# --- Terminal host ---
# True:  classic console. No tabs, looks more like an app, but text rendering and zoom are worse.
# False: Windows Terminal. Tabs, better text rendering and zoom. If it is not installed: the classic console.
use_classic_terminal = True

# --- Banner ---
# The program name in large letters at the start of the terminal, Setup and the dev tools.
show_program_name_banner = True

# --- Terminal colors ---
# Background color: 0=Black,1=Blue,2=Green,3=Aqua,4=Red,5=Purple,6=Yellow,7=White,8=Gray,9=LightBlue. "" for default:
terminal_bg_color = "0"
# Text color: A=LightGreen,B=LightAqua,C=LightRed,D=LightPurple,E=LightYellow,F=BrightWhite. "" for default:
terminal_text_color = "F"

# endregion

# region Fine-tuning: package sources, uv and Python

# --- Package sources ---
# A requirements file or pyproject.toml whose packages are installed in addition to "packages", e.g.
# "..\\requirements.txt". A package may not be in both places. The launcher only reads it. "" for none.
# More: MANUAL.md.
requirements_path = ""
# Names of [dependency-groups] or [project.optional-dependencies] to install from the pyproject.toml of
# requirements_path. [] for only the main dependencies.
dependency_groups: List[str] = []
# Package indexes to search before PyPI, in this order, as "name=url" or just the url, e.g.
# ["mycorp=https://pkgs.example.com/simple"]. Never put a password or token here: this file is shared.
# More: MANUAL.md.
package_indexes: List[str] = []

# --- Where uv and Python come from ---
# The dev tool "make-self-contained" sets these three to "local", for a folder that runs on other PCs without
# internet. "undo-self-contained" sets them back.
# [bootstrap] Where the app's Python comes from:
#   "uv_user"  uv installs it in its per-user folder, shared by projects
#   "local"    uv installs it inside this project (code/pyapp/generated/pythons)
#   "system"   a Python already installed on this PC; nothing is downloaded
python_source = "uv_user"
# [bootstrap] Which uv to use if there is a "global" one (on PATH) and a "local" one (code/pyapp/generated/uv):
uv_prefer = "global"
# [bootstrap] Where to install a missing uv: "global" (for your Windows user, on PATH), "local" or "never":
uv_install_if_missing = "global"

# --- uv ---
# [bootstrap] "" for the latest uv, an exact version like "0.11.32", or a range like ">=0.9,<1".
# A global uv that does not fit is not changed; a local one is installed instead. More: MANUAL.md.
uv_version = ""
# [bootstrap] For python_source = "uv_user": register the Python in Windows (py launcher) and put python3.x.exe on PATH:
register_python_globally = True
# [bootstrap] Download cache: "global" (uv's per-user cache or UV_CACHE_DIR) or "local" (in code/pyapp/generated, grows):
uv_cache = "global"
# [bootstrap] Use Windows' certificate store for downloads (needed behind some company proxies):
use_system_certificates = False

# endregion

# region Fine-tuning: running and stopping

# --- Arguments, environment and working folder ---
# Arguments passed to main.py, each as a string, e.g. ["--verbose"]:
main_args: List[str] = []
# Environment variables set for main.py, e.g. {"MY_SETTING": "1"}. PYTHON* variables have no effect on it.
main_environment: Dict[str, str] = {}
# Working folder of main.py: "" for the main script's folder, "<shortcut>" for the one Windows starts the shortcut
# in, or an existing folder, absolute or relative to this file. Imports are unchanged. More: MANUAL.md.
working_directory = ""

# --- Stopping and time limit ---
# Ctrl+C: "interrupt" (normal KeyboardInterrupt), "ignore", or "confirm" (Windows Yes/No dialog).
# Stop, Ctrl+Break and Task Manager still end the app. More: MANUAL.md.
keyboard_interrupt_action = "interrupt"
# Seconds an app gets to close by itself after Stop, or when instance_policy "replace" ends it. Then it is
# terminated. 0 terminates it at once, without cleanup. More: MANUAL.md.
stop_timeout_seconds: float = 3
# Longest run in seconds, for unattended runs that must not hang. The app is then stopped, which counts as a
# failure. None: no limit.
execution_timeout_seconds: Optional[float] = None

# --- After a crash ---
# Start the app again after a crash, up to this many times in a row. 0: never.
# Not after Ctrl+C, Stop, a missing package or a launcher error.
restart_after_crash = 0
# Cleanup script to run once after a hard crash of the Python interpreter; absolute, or relative to this file.
# "" for none. More: MANUAL.md.
after_interpreter_crash_script = ""

# endregion

# region Fine-tuning: tests, problem reports and launcher updates

# --- App tests and checks ---
# Which app tests run when, e.g. {"commit": None, "push": "smoke", "push_main": "all", "github_actions": "all"}.
# Suites: "smoke", "standard" (no slow tests), "slow", "all", None (off). {} keeps the usual runs of git_hooks and
# GitHub. Run Setup after a change. More: MANUAL.md.
test_runs: Dict[str, Optional[str]] = {}
# How many app tests run at the same time (pytest only). Tests that share files, hardware or exact timing can
# fail in parallel, so try it first: dev run-tests --workers 4
app_test_workers: int = 1
# Also run the app tests on these Python versions in the GitHub checks, e.g. ["3.10"], with the newest packages
# that "packages" allows. Try it first: dev run-tests --python 3.10
test_python_versions: List[str] = []
# Folders that Ruff and Pyrefly skip in the app checks, relative to the repository root, e.g. ["code/vendor"].
app_check_exclude_folders: List[str] = []

# --- Problem reports and launcher updates ---
# The crash window offers to copy the report. It has paths and the error message, but no variable values.
crash_report_copy_button = True
# How many of the app's last printed lines pyapp_api.report_issue() can include, cleaned of secrets and
# personal data. Kept in memory only, also when logs are off. 0: none.
issue_log_lines = 300
# Tell you in Setup and the developer menu when a newer PyApp-Template release exists. Asks GitHub at most once
# a day and never updates anything by itself.
check_for_launcher_updates = False

# endregion

# region Fine-tuning: icons, jump list and project folder

# --- Icons ---
# Size of the symbol in the corner of the shortcut and terminal icons, tile included, as a share of the icon:
# more than 0 and at most 1. After changing these three, run "regenerate icons.cmd" and Setup.
icon_symbol_size = 0.6
# Put the symbols on a tile (icons/symbol_tile.png, which you can replace). False shows them alone.
icon_symbol_tile = True
# How much of the tile the symbol fills, more than 0 and at most 1 (up to the edge).
icon_symbol_tile_fill = 0.9

# --- Taskbar jump list ---
# Taskbar right-click menu, in this order: "on", "off", or "auto" to follow the shortcut's setting. Entries whose
# requirements are missing are left out. Give each separator its own key, like "SEPARATOR_1". {} clears the menu.
# Run Setup to apply. More: MANUAL.md.
taskbar_jump_list: Dict[str, str] = {
    "settings": "auto",
    "open_code": "auto",
    "logs": "auto",
    "crash_logs": "auto",
    "project_folder": "on",
    "folder": "auto",
    "SEPARATOR_1": "auto",
    "minimize_to_tray": "on",
    "always_on_top": "on",
    "SEPARATOR_2": "auto",
    "help": "on",
    "report_problem": "on",
    "request_feature": "on",
    "check_for_updates": "on",
    "change_version": "on",
    "SEPARATOR_3": "auto",
    "restart": "on",
    "stop": "auto",
    "SEPARATOR_4": "auto",
    "terminal": "auto",
    "no_terminal": "auto",
    "browser_terminal": "auto",
}
# Titles by entry; <folder> works here too. "" or a missing one uses the shortcut's name without program_name,
# e.g. "Settings" from "<program_name> (Settings)".
jump_list_labels: Dict[str, str] = {
    "terminal": "Start with terminal",
    "no_terminal": "Start without terminal",
    "browser_terminal": "Start in browser",
    "project_folder": "Open app folder",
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

# --- Batch shortcuts and hidden files ---
# Setup also creates a .cmd file per enabled shortcut in batch_shortcuts, for starts with arguments (added to
# main_args). Run Setup to apply.
generate_batch_shortcuts_for_args_launch = False
# Windows' hidden attribute of files and folders directly in the project folder: True hides, False unhides.
# Applied by Setup and at every start.
hide_root_items: Dict[str, bool] = {
    ".github": True,
    ".vscode": True,
    ".gitignore": True,
    ".gitattributes": True,
    "AGENTS.md": True,
    "pyproject.toml": True,
}

# endregion

# region Fine-tuning: log format

# --- Log details ---
# False: remove the log if the app printed nothing and ended successfully. True: keep it; it tells when the app
# ran, and for how long.
keep_log_without_prints = False
# Names of the files in "logs" and "crash logs". Accepts strftime codes. An ID of the run is added at the end
# (in compiled apps a number, if the name exists).
log_file_name = "log_%Y-%m-%d_%H-%M-%S.txt"
crash_log_file_name = "crash_log_%Y-%m-%d_%H-%M-%S.txt"
# Text added before each print and input in the log file (same format as print_prefix):
log_print_prefix = "%y-%m-%d %H:%M | "
log_input_prefix = ""
# Text added in the window at the end of each printed line and after each input prompt, in the same format,
# e.g. " (%H:%M:%S)". "" for none.
print_postfix = ""
input_postfix = ""
# The same in the log file:
log_print_postfix = ""
log_input_postfix = ""
# In Windows Terminal, a click on "path:line" in a crash report opens that line in "vscode", "cursor" or
# "pycharm" (must be installed). "" for no links. More: MANUAL.md.
traceback_link_editor = "vscode"

# endregion

# region Fine-tuning: sounds, notifications and titles

# --- Sounds ---
# Sound files for "sound" in on_success / on_failure; environment variables such as %WINDIR% work. "" for none.
sound_after_success = r"%WINDIR%\Media\notify.wav"
sound_after_failure = r"%WINDIR%\Media\Windows Critical Stop.wav"

# --- Windows notification texts ---
# Plain text. Use f-strings for program_name. These are filled in when the app ends:
# {outcome}, {message}, {log_path}, {crash_log_path}. Other braces stay as they are.
windows_notification_title = f"{program_name}"
windows_notification_message_on_success = f"{program_name} finished successfully."
windows_notification_message_on_failure = "{message}"

# --- Terminal titles ---
# Title of the app's terminal, e.g. f"{program_name} (Terminal)" to tell it apart from the app's own windows:
terminal_title = f"{program_name}"
# Its titles after the app ended:
title_after_success = f"[Finished] {program_name}"
title_after_failure = f"[Failure] {program_name}"
title_after_keyboard_interrupt = f"[KeyboardInterrupt] {program_name}"

# endregion

# region Fine-tuning: windows and terminal

# --- App window details ---
# Give the app's windows the project icon (icons/icon.ico) while they have none or their GUI framework's default.
# An icon the app sets itself is kept.
set_app_window_icon = True
# Give them program_name as title while they have none or a default one such as "tk". A title the app sets is kept.
set_app_window_title = True
# Open the app's first window where, and as large as, it was when the app last closed (remembered per PC).
remember_app_window_placement = True
# Explain the tray icon with a notification when a window is hidden there, until it was restored from the tray once.
notify_when_hidden_in_tray = True

# --- Terminal window ---
# Bring the classic console/browser terminal forward on the app's first output (once). Hidden starts stay hidden.
bring_to_front_on_first_print = False
# Show a moving bar on the taskbar button while the program runs (activity, not a percentage).
# Without a terminal it goes on the app's own windows.
have_running_animation_in_taskbar = False
# Wrap long output lines. False: characters at the right edge may be overwritten; the browser terminal scrolls
# instead and has its own switch. Log files keep the full output.
wrap_terminal_output = True
# Windows Terminal only: tab bar color, e.g. "#3B78FF". "" for Windows default.
windows_terminal_tab_color = "#3B78FF"
# Opacity of the native terminal window, text included: 1 = opaque, 0.8 = 80%; more than 0 and at most 1.
# None keeps the terminal's default.
terminal_opacity = None
# Keep the native terminal above other windows; app_window_always_on_top does the same for the app's own windows.
always_on_top = False
# Classic console only. False removes the button and blocks the command in the window's menu.
# Windows may gray out a single button instead of removing it.
allow_minimize = True
allow_maximize = True

# --- Closing a running terminal or tab ---
#   "close"   end the program (all terminals)
#   "block"   disable the console's Close command (classic console only; Stop still works)
#   "prompt"  ask before leaving the page (browser only)
#   "hide"    keep running; reopen the tab's address to reconnect (browser only)
# Other terminals refuse to start with a mode they do not support. More: MANUAL.md.
confirm_on_close = "close"

# --- Browser terminal ---
# Address of the browser terminal, the same at every start. "" chooses http://<program name>.localhost:<port>;
# or set one, e.g. "http://127.0.0.1:8765". A private key is added to it. More: MANUAL.md.
browser_terminal_address = ""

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
