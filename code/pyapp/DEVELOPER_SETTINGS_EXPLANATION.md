# Developer settings explained

Search this page for a word, then change the setting in [developer_settings.py](developer_settings.py), where its
comment has the full description. The defaults are those of PyApp-Template, not the values of your app.
Do not edit this page: Setup replaces it with the one of the installed launcher.

## Program

| Setting | Default | What it does |
| --- | --- | --- |
| `program_name` | `"PyApp-Template"` | Used for the shortcuts and window titles |
| `app_version` | `None` | The app's version, e.g. "1.2.0": shown below the name banner and on the splash screen, given to the app as APP_VERSION, and needed for check_for_app_updates. Raise it with each release. None: no version is shown. |

## Saved settings

| Setting | Default | What it does |
| --- | --- | --- |
| `user_state_id` | `f"{program_name}"` | App profile ID. PyApp converts it to a lowercase, Windows-safe folder name (for example "PyApp-Template" becomes "pyapp-template"). Use a fixed ID before renaming a released app. Empty disables user state. |
| `user_state_mode` | `"prompt_installed"` | One storage choice for user settings, logs, crash logs and the GUI profile. "prompt_installed" uses installed storage unless both copies differ and you choose portable. … |
| `user_data_folder` | `"{documents}/{program_name}"` | Installed data folder. {documents} uses the current user's Windows Documents location. {program_name} uses a filename-safe app name. Paths such as "My Apps/Data" start in Documents. |

## Python and packages

| Setting | Default | What it does |
| --- | --- | --- |
| `python_version` | `"3.14"` | \[bootstrap\] Python version requested from uv: "" newest stable Python, chosen once and then kept (see dev tool "update-python") "3.14" any 3.14.x (uv picks the newest patch) "3.14.6" exactly that patch "3.14t" free-threaded build … |
| `packages` | `""" # Copy-paste needed packages here """` | Packages the app needs, one per line between the triple quotes, like a requirements.txt: PyPI names with optional version limits such as numpy\>=2 or pillow==11.\*; # comments and --hash options are fine. Only strings are accepted; use "" for no packages. … |
| `requirements_path` | `""` | A requirements file whose packages are installed in addition to "packages" (relative to this file), e.g. "..\\requirements.txt"; The launcher only reads it: the dev tools change "packages", so a package from this file is removed in the file itself. … |

## Entry point, arguments and crash restarts

| Setting | Default | What it does |
| --- | --- | --- |
| `main_script_path` | `"..\\main.py"` | The Python file the launcher runs. It must be inside the code folder, but not in code/pyapp. Imports start from its folder, like `python main.py`. The Edit Code shortcut follows it. The code folder is also on the import path, after the main script's folder. |
| `main_args` | `[]` | String arguments passed to main.py |
| `restart_after_crash` | `0` | After the app crashed (an error, sys.exit(non-zero), a hard interpreter crash): start it again, the same way, up to this many times in a row (per start by hand); the report shows for 3 s, and the log notes it. 0 never. … |

## Started while already running

| Setting | Default | What it does |
| --- | --- | --- |
| `instance_policy` | `"allow"` | "allow" start another instance "focus" bring the running instance's window to the front instead, also from the system tray (offers a restart if it has no window) "prevent" do not start … |

## Startup

| Setting | Default | What it does |
| --- | --- | --- |
| `show_splash_screen_for_no_terminal_start` | `True` | Only for no-terminal starts: show a branded, animated splash during environment preparation and startup. No extra packages; skipped for minimized starts. Closes when the app's first window shows (or the app ends; at most 30 s after the app started). … |
| `splash_screen_messages` | `[ "Built with PyApp-Template launcher", ]` | A line under the app name; each start shows the next one (in this order, repeating; remembered per PC in pyapp/generated). A long message wraps to up to three lines (roughly 110 characters). … |
| `start_with_windows` | `False` | Start automatically when this Windows user signs in. Run Setup to apply or remove the Startup shortcut. |
| `windows_startup_launch_mode` | `"terminal"` | Which launcher to use at sign-in: "no_terminal", "terminal" (configured conhost/WT), or "browser". |
| `start_minimized` | `False` | Start with the window minimized. Without a terminal: the app's first window (later ones open normally). |
| `start_maximized` | `False` | Maximize the window on start; takes precedence over start_minimized. Terminal: the native terminal or browser window. Without a terminal: the app's first window. |

## Sleep

| Setting | Default | What it does |
| --- | --- | --- |
| `prevent_sleep` | `False` | While main.py runs, request protection against automatic idle sleep / display timeout. Both off: Windows power settings apply. Explicit Sleep, lid actions and policy still apply. |
| `keep_display_awake` | `False` | See `prevent_sleep`. |

## Repository and feedback

| Setting | Default | What it does |
| --- | --- | --- |
| `github_repository` | `""` | The app's repository, for problem reports, feature requests and update checks: "" the GitHub repository of this folder's git remote "origin", found by itself (a copy without git, e.g. from a zip, has none … |
| `problem_reports` | `True` | Let the people using the app open a prefilled problem report / feature request on github_repository: the crash window, the jump list entries, pyapp_api.report_issue and code/pyapp/bugs_and_feature_requests. False: they are left out. |
| `feature_requests` | `True` | See `problem_reports`. |

## Updates

| Setting | Default | What it does |
| --- | --- | --- |
| `check_for_app_updates` | `True` | Tell the people using the app when a newer release of it is on github_repository: its latest release tag (e.g. "v1.3.0") is compared with app_version; a Windows notification (a click opens the release page) once per new version. … |
| `keep_on_update` | `[]` | Files and folders of the app that an update or downgrade (dev tool "update-app", also in "Check for updates") must not replace even though the app ships them, relative to the project folder, e.g. \["code/presets", "code/calibration\*.json"\]. … |

## GitHub Actions and Git hooks

| Setting | Default | What it does |
| --- | --- | --- |
| `github_actions` | `["leaks-main", "checks-main"]` | GitHub Actions for this app; Setup creates or removes their files in .github/workflows (not in PyApp-Template itself, which tests with its own): "leaks-main" / "leaks-all": check for secrets and personal data on pushes and PRs "checks-main" / "checks-all" … |
| `github_compilation_preset` | `[]` | Presets for GitHub Actions compilation, from compilation/presets.json or modifiable_presets.json. List the presets to build in order, or leave \[\] to skip compilation. |
| `git_hooks` | `["leaks"]` | Git hooks for this app's repository; Setup points Git at them (core.hooksPath), when this folder is a Git repository: "leaks" before each commit: look for secrets and personal data in the staged changes "ruff" before each commit … |

## Shortcuts

| Setting | Default | What it does |
| --- | --- | --- |
| `terminal_shortcut_name` | `f"{program_name}"` | Which shortcuts Setup creates and their names; "" for no such shortcut. Run Setup after a change. Three also need a setting below: Settings user_settings_path, Folder open_folder_path and Help help_url_or_path. … |
| `no_terminal_shortcut_name` | `f"{program_name} (No-Terminal)"` | See `terminal_shortcut_name`. |
| `browser_terminal_shortcut_name` | `f"{program_name} (Browser)"` | See `terminal_shortcut_name`. |
| `open_settings_shortcut_name` | `f"{program_name} (Settings)"` | See `terminal_shortcut_name`. |
| `stop_shortcut_name` | `f"{program_name} (STOP)"` | See `terminal_shortcut_name`. |
| `open_log_folder_shortcut_name` | `f"{program_name} (Logs)"` | See `terminal_shortcut_name`. |
| `open_crash_log_folder_shortcut_name` | `f"{program_name} (Crash-Logs)"` | See `terminal_shortcut_name`. |
| `open_code_shortcut_name` | `f"{program_name} (Edit-Code)"` | See `terminal_shortcut_name`. |
| `open_folder_shortcut_name` | `f"{program_name} (<folder>)"` | See `terminal_shortcut_name`. |
| `open_help_shortcut_name` | `f"{program_name} (Help)"` | See `terminal_shortcut_name`. |

## What the Settings, Folder and Help shortcuts open

| Setting | Default | What it does |
| --- | --- | --- |
| `user_settings_path` | `"..\\settings.py"` | Editable portable settings file (any file type; "" disables the shortcut). The installed copy is in user_data_folder. For the default path below, Setup seeds a missing settings.py from default_settings.py next to this file. The app can use import settings. … |
| `open_folder_path` | `""` | Folder that the Folder shortcut opens, e.g. where the app saves captures or exports, relative to this file, such as "..\\..\\captures"; created on the first click. "" to disable. … |
| `help_url_or_path` | `""` | Help that the Help shortcut and the taskbar menu's "help" entry open … |

## Shortcut locations

| Setting | Default | What it does |
| --- | --- | --- |
| `start_menu_shortcuts` | `True` | The project folder always gets all enabled shortcuts. Setup removes earlier ones that are no longer wanted. Start Menu: a folder named after program_name with all enabled shortcuts, the ones that start the app first |
| `desktop_shortcuts` | `[]` | Desktop: a list of "terminal", "no_terminal", "browser_terminal", "stop", "settings", "logs", "crash_logs", "open_code", "folder", "help". Example: \["no_terminal"\] |

## Logging and prints

| Setting | Default | What it does |
| --- | --- | --- |
| `enable_log_for_terminal_start` | `True` | Write a log file into the folder "logs" (in user_data_folder; in portable mode in the project folder). Logging turns stdout/stderr into pipes, so turn the terminal one off if the app needs a real console (TTY) |
| `enable_log_for_no_terminal_start` | `True` | Without a terminal, the log is the only place where prints end up |
| `print_prefix` | `""` | Text added before each print and input in the window. Accepts strftime codes, e.g. "%H:%M:%S \| " or "%y-%m-%d %H:%M:%S \| " (with the date as 2-digit year-month-day). "" to disable. |
| `input_prefix` | `""` | See `print_prefix`. |

## Crash logs

| Setting | Default | What it does |
| --- | --- | --- |
| `enable_crash_log` | `True` | A text file with the error report in the folder "crash logs" (next to "logs"), written after every failure and after Ctrl+C. It also has everything the app printed, if logging is on. |

## When the program ends

| Setting | Default | What it does |
| --- | --- | --- |
| `on_success` | `["close"]` | What happens then. Put the actions you want into the lists, e.g. \["sound", "notify"\]; \[\] for none … |
| `on_failure` | `["sound", "to_front"]` | See `on_success`. |
| `on_ctrl_c` | `[]` | See `on_success`. |

## App windows

| Setting | Default | What it does |
| --- | --- | --- |
| `close_app_window_to_tray` | `False` | The X of the app's first window (and Alt+F4) hides it into the system tray instead of closing the app; its tray icon restores it, the tray's Stop and the Stop shortcut still end it (any framework; pyapp_api.close_to_tray()). |
| `app_window_always_on_top` | `False` | Keep the app's windows above other windows (any framework: Tk, Qt, wx, pygame, ...); always_on_top does the same for the classic terminal. The jump list's "always_on_top" switches the app's windows, or the terminal if there are none … |
| `app_window_title_bar` | `"dark"` | Title bar of the app's windows: "dark", "light", "windows" (follows Windows' app mode), or "" to leave it. |

## Terminal host

| Setting | Default | What it does |
| --- | --- | --- |
| `use_classic_terminal` | `True` | True: classic console (conhost.exe). No tabs, looks more like an app, but text rendering and zoom are worse. False: Windows Terminal (wt.exe). Tabs, better text rendering and zoom. … |

## Banner

| Setting | Default | What it does |
| --- | --- | --- |
| `show_program_name_banner` | `True` | The program name in large ASCII-art letters at the start of the app's terminal (not without one), and at the top of the Setup and dev tools windows and while Python or the packages are being installed. Never twice in the same window. … |

## Terminal colors

| Setting | Default | What it does |
| --- | --- | --- |
| `terminal_bg_color` | `"0"` | Background color: 0=Black,1=Blue,2=Green,3=Aqua,4=Red,5=Purple,6=Yellow,7=White,8=Gray,9=LightBlue. "" for default |
| `terminal_text_color` | `"F"` | Text color: A=LightGreen,B=LightAqua,C=LightRed,D=LightPurple,E=LightYellow,F=BrightWhite. "" for default |

## Package sources

| Setting | Default | What it does |
| --- | --- | --- |
| `dependency_groups` | `[]` | Additional \[dependency-groups\] or \[project.optional-dependencies\] names from the pyproject.toml that requirements_path names. Leave empty for only the main dependencies or when using a plain requirements file. |
| `package_indexes` | `[]` | Package indexes besides PyPI, for packages that are not on PyPI (e.g. a company index), as "name=url" (or just the url); uv looks in them first, in this order. Never put a password or token in the url: this file is shared. … |

## Where uv and Python come from

| Setting | Default | What it does |
| --- | --- | --- |
| `python_source` | `"uv_user"` | The dev tool "make-self-contained" sets these three to "local" and puts uv, Python and all packages into code/pyapp/generated: the folder then runs on other PCs without internet or installing anything. "undo-self-contained" sets them back to what they were. … |
| `uv_prefer` | `"global"` | \[bootstrap\] Which uv to use when both a global (on PATH) and a local (code/pyapp/generated/uv) uv exist: "global" \| "local" |
| `uv_install_if_missing` | `"global"` | \[bootstrap\] Where uv is installed when none is found: "global" (for your Windows user, added to your user PATH) \| "local" \| "never" |

## uv

| Setting | Default | What it does |
| --- | --- | --- |
| `uv_version` | `""` | uv_prefer and uv_install_if_missing: see "Where uv and Python come from" above. \[bootstrap\] uv_version: "" for the latest, an exact version like "0.11.32", or a range like "\>=0.9,\<1" A global uv that does not satisfy uv_version is not changed … |
| `register_python_globally` | `True` | \[bootstrap\] For python_source = "uv_user": also register the Python in Windows (py launcher) and put python3.x.exe on PATH |
| `uv_cache` | `"global"` | \[bootstrap\] uv download cache: "global" (uv's per-user cache, or your UV_CACHE_DIR if set) or "local" (code/pyapp/generated/uv-cache, grows over time) |
| `use_system_certificates` | `False` | \[bootstrap\] Use Windows' certificate store for downloads (needed behind some company proxies) |

## Environment and working folder

| Setting | Default | What it does |
| --- | --- | --- |
| `main_environment` | `{}` | Environment variables set for main.py, e.g. {"MY_SETTING": "1"}. PYTHON\* variables have no effect on main.py itself, because it runs with -E. |
| `use_shortcut_start_folder` | `False` | Working folder. True: keep the folder Windows starts the shortcut in; False: main script folder. Setup leaves "Start in" empty so it does not pin a moved shortcut to its old folder. Windows chooses the starting folder … |
| `working_directory` | `""` | Explicit working folder for main.py: absolute, or relative to this developer_settings.py. "" keeps use_shortcut_start_folder above. The folder must already exist; imports are unchanged. |

## Stopping, time limit and recovery

| Setting | Default | What it does |
| --- | --- | --- |
| `keyboard_interrupt_action` | `"interrupt"` | Ctrl+C / SIGINT: "interrupt" (normal KeyboardInterrupt), "ignore", or "confirm" (Windows Yes/No dialog). Stop/replacing a run still interrupts or terminates it. Explicit raise KeyboardInterrupt and handlers installed by the app itself are not suppressed. … |
| `stop_timeout_seconds` | `3` | Stop shortcut and instance_policy "replace": seconds a running instance gets to close by itself (its windows receive a normal close request, a console app gets Ctrl+C) before it is terminated. … |
| `execution_timeout_seconds` | `None` | Longest run in seconds; then it is stopped without cooperative cleanup, like the Stop shortcut (asked to close, terminated after stop_timeout_seconds) and the run counts as a failure: crash log, failure sound and notification. … |
| `after_interpreter_crash_script` | `""` | Optional non-interactive cleanup script after a detected hard interpreter crash. "" disables it. Absolute, or relative to this file; runs once in a fresh managed Python with the app's working folder/environment. … |

## Problem reports and launcher updates

| Setting | Default | What it does |
| --- | --- | --- |
| `crash_report_copy_button` | `True` | Let the people using the app send you a crash: the crash window offers to copy the report, and with problem_reports to open a prefilled issue on github_repository. Variable values are never included … |
| `issue_log_lines` | `300` | How many of the app's last printed lines pyapp_api.report_issue() can include, cleaned of secrets and personal data. Kept in memory only (at most 1000 characters per line), also when logs are off. 0: none. |
| `check_for_launcher_updates` | `False` | Tell you in Setup and the developer menu when a newer launcher (PyApp-Template release) exists. Asks GitHub at most once a day; never updates anything by itself. Off by default: it contacts GitHub. |

## App tests and checks

| Setting | Default | What it does |
| --- | --- | --- |
| `test_runs` | `{}` | Which app tests run automatically. Leave empty to keep the git_hooks "tests" behavior and the usual CI run. Example: {"commit": None, "push": "smoke", "push_main": "all", "github_actions": "all"}. Optional "commit_main" overrides "commit" on main. … |
| `app_test_workers` | `1` | How many app tests run at the same time, with pytest only; 1 runs them one after another. This also applies to GitHub Actions, whose slower PCs gain less. … |
| `test_python_versions` | `[]` | Also run the app tests on these Python versions in the GitHub checks, for example \["3.10"\] if people use the app in their own Python 3.10. They get the newest packages that the "packages" setting allows. Try it first: dev run-tests --python 3.10 |
| `app_check_exclude_folders` | `[]` | Extra folders to skip for Ruff and Pyrefly in local app checks and GitHub Actions. Paths are relative to the repository root, for example \["code/vendor", "code/tests/fixtures"\]. |

## Icons

| Setting | Default | What it does |
| --- | --- | --- |
| `icon_symbol_size` | `0.6` | Size of the symbol in the corner of the shortcuts' icons and of the terminal's success and failure icons, tile included: the share of the icon's width and height, more than 0 and at most 1. Run "regenerate icons.cmd" and Setup to apply |
| `icon_symbol_tile` | `True` | Put these symbols on a tile, so they stand out and share one style. The tile is icons/symbol_tile.png, which you can replace. False shows the symbols alone. Run "regenerate icons.cmd" and Setup to apply |
| `icon_symbol_tile_fill` | `0.9` | How much of the tile's width or height the symbol fills, more than 0 and at most 1 (1 = up to the edge). Run "regenerate icons.cmd" and Setup to apply |

## Taskbar jump list

| Setting | Default | What it does |
| --- | --- | --- |
| `taskbar_jump_list` | (see the file) | Taskbar right-click menu, in dictionary order. Use "on" or "off" for menu actions. Shortcut entries also accept "auto" to follow the shortcut setting. "on" shows an available action even without a named shortcut. … |
| `jump_list_labels` | (see the file) | Titles by entry. "" or an omitted label uses the shortcut name without program_name when available, e.g. "Settings" from "\<program_name\> (Settings)". Labels support \<folder\>. |

## Batch shortcuts and hidden files

| Setting | Default | What it does |
| --- | --- | --- |
| `generate_batch_shortcuts_for_args_launch` | `False` | Setup also creates matching .cmd entry points in root/batch_shortcuts (same enabled shortcuts). Start batches append their command-line arguments to main_args. No-terminal batches wait for startup acknowledgement; they can briefly show their calling console. … |
| `hide_root_items` | (see the file) | Windows hidden attribute for files and folders directly in the project root: True hides, False unhides. Applied by Setup and at every start. The names must refer to direct children of the root. |

## Log details

| Setting | Default | What it does |
| --- | --- | --- |
| `keep_log_without_prints` | `False` | False: the log is removed when the app printed nothing and ended successfully. True: it stays and tells when the app ran, and for how long. |
| `log_file_name` | `"log_%Y-%m-%d_%H-%M-%S.txt"` | Names of the files in "logs" and "crash logs". Accepts strftime codes. An ID of the run is added at the end (in compiled apps a number, if the name exists). |
| `crash_log_file_name` | `"crash_log_%Y-%m-%d_%H-%M-%S.txt"` | See `log_file_name`. |
| `log_print_prefix` | `"%y-%m-%d %H:%M \| "` | Text added before each print and input in the log file (same format as print_prefix) |
| `log_input_prefix` | `""` | See `log_print_prefix`. |
| `print_postfix` | `""` | Text added in the window at the end of each printed line and after each input prompt, in the same format, e.g. " (%H:%M:%S)" or " (%y-%m-%d %H:%M:%S)". "" for none. |
| `input_postfix` | `""` | See `print_postfix`. |
| `log_print_postfix` | `""` | Text added at the end of each printed line and after each input prompt in the log file |
| `log_input_postfix` | `""` | See `log_print_postfix`. |
| `traceback_link_editor` | `"vscode"` | In Windows Terminal, a click on a frame's "path:line" in a crash report opens that line in: "vscode", "cursor" or "pycharm" that editor (it must be installed … |

## Sounds

| Setting | Default | What it does |
| --- | --- | --- |
| `sound_after_success` | `r"%WINDIR%\Media\notify.wav"` | Sound files; relative paths start at this file, %WINDIR% and other environment variables expand. "" means no sound. "sound" in on_success / on_failure above decides when it plays. |
| `sound_after_failure` | `r"%WINDIR%\Media\Windows Critical Stop.wav"` | See `sound_after_success`. |

## Windows notification texts

| Setting | Default | What it does |
| --- | --- | --- |
| `windows_notification_title` | `f"{program_name}"` | Use f-strings here for program_name. Only details known at exit are substituted later: {outcome}, {message}, {log_path}, {crash_log_path}. Other braces stay literal. The title and message are plain text; quotes, &, \< and non-ASCII characters are safe. |
| `windows_notification_message_on_success` | `f"{program_name} finished successfully."` | See `windows_notification_title`. |
| `windows_notification_message_on_failure` | `"{message}"` | See `windows_notification_title`. |

## Terminal titles

| Setting | Default | What it does |
| --- | --- | --- |
| `terminal_title` | `f"{program_name}"` | Title of the app's terminal (window, Windows Terminal tab or browser tab), e.g. f"{program_name} (Terminal)" to tell it apart from the app's own windows, which show program_name (set_app_window_title) |
| `title_after_success` | `f"[Finished] {program_name}"` | Completion titles are evaluated here; use f-strings to include program_name. |
| `title_after_failure` | `f"[Failure] {program_name}"` | See `title_after_success`. |
| `title_after_keyboard_interrupt` | `f"[KeyboardInterrupt] {program_name}"` | See `title_after_success`. |

## App window details

| Setting | Default | What it does |
| --- | --- | --- |
| `set_app_window_icon` | `True` | Give the app's own windows the project icon (icons/icon.ico) while they show their GUI framework's default (e.g. Tk's feather, the Python icon, or none). Works for any framework; an icon the app sets itself is kept. … |
| `set_app_window_title` | `True` | Give them program_name as title while they show a default one ("tk", "python", "pygame window", or none). A title the app sets itself is kept. |
| `remember_app_window_placement` | `True` | Open the app's first window where, and as large as, it was when the app last closed (remembered per PC). |
| `notify_when_hidden_in_tray` | `True` | The Windows notification that explains the tray icon when a window is hidden into the tray (the jump list's "Minimize to tray" and close_app_window_to_tray), until the window was restored from the tray once. False hides it silently. |

## Terminal window

| Setting | Default | What it does |
| --- | --- | --- |
| `bring_to_front_on_first_print` | `False` | Restore the classic console/browser terminal on the app's first print/error output (once). Hidden starts stay hidden; native Windows Terminal focus is unsupported. Windows may restrict focus. |
| `have_running_animation_in_taskbar` | `False` | Show Windows' moving, indeterminate progress indicator on the taskbar button while the program runs. This is activity, not a percentage; it is cleared/replaced when the app ends. Without a terminal it goes on the app's own windows, each once when it appears. |
| `wrap_terminal_output` | `True` | Wrap long output lines (conhost and WT). False uses Windows native no-wrap mode: characters at the right edge may be overwritten; this does not add horizontal scrolling. Browser: default for its live Wrap lines switch … |
| `windows_terminal_tab_color` | `"#3B78FF"` | Windows Terminal only (use_classic_terminal = False): tab bar color, e.g. "#3B78FF". "" for Windows default. |
| `terminal_opacity` | `None` | Native terminal window (conhost and Windows Terminal); browser windows are left alone. Alpha affects the entire window, including text: 1 = opaque, 0.8 = 80% opaque; 0 \< value \<= 1. None preserves the host's default opacity. |
| `always_on_top` | `False` | Keep the native terminal above other windows (does not repeatedly take keyboard focus); app_window_always_on_top does the same for the app's own windows. |
| `hide_minimize_button` | `False` | Classic conhost only; Windows may disable a single button rather than hide it. Windows Terminal draws its own caption buttons, so these do not apply there. |
| `hide_maximize_button` | `False` | See `hide_minimize_button`. |
| `allow_minimize` | `True` | Permit the corresponding system-menu commands and caption actions (classic conhost only) |
| `allow_maximize` | `True` | See `allow_minimize`. |

## Closing a running terminal or tab

| Setting | Default | What it does |
| --- | --- | --- |
| `confirm_on_close` | `"close"` | Closing a terminal/tab while the program runs: "close" end the program as usual (all hosts) "block" disable the classic console's Close command (conhost only; Stop still works) "prompt" browser's leave-page confirmation (browser only … |

## Browser terminal

| Setting | Default | What it does |
| --- | --- | --- |
| `browser_terminal_address` | `""` | The browser terminal shortcut (browser_terminal_shortcut_name) shows the console as a terminal in a new tab of your default browser instead, with the same input, Ctrl+C, colors and titles … |
