# Developer settings explained

Search this page for a word, then change the setting in [developer_settings.py](developer_settings.py), where its
comment has the full description. The defaults are those of PyApp-Template, not the values of your app.
Do not edit this page: Setup replaces it with the one of the installed launcher.

## Program

| Setting | Default | What it does |
| --- | --- | --- |
| `program_name` | `"PyApp-Template"` | Used for the shortcuts and window titles |
| `app_version` | `None` | The app's version, e.g. "1.2.0": shown at the start, given to the app as APP_VERSION and needed for check_for_app_updates. Raise it with each release. None: no version is shown. |

## Python and packages

| Setting | Default | What it does |
| --- | --- | --- |
| `python_version` | `"3.14"` | \[bootstrap\] "3.14" (its newest patch), "3.14.6" (exactly that one), a range such as "3.12-3.14" or "\>=3.12", or "" for the newest stable Python, chosen once and then kept. A later change offers a migration menu. More: MANUAL.md. |
| `packages` | `""" # Copy-paste needed packages here """` | Packages the app needs, one per line like in a requirements.txt, e.g. numpy\>=2 or pillow==11.\*; "" for none. Their exact versions are kept in pyapp/generated/uv.lock (commit that file). The dev tools "add", "remove" and "find-imports" edit this for you. … |

## Main script

| Setting | Default | What it does |
| --- | --- | --- |
| `main_script_path` | `"..\\main.py"` | The Python file the launcher runs: inside the code folder, but not in code/pyapp. Imports start from its folder, like `python main.py`, then from the code folder. |

## Saved settings

| Setting | Default | What it does |
| --- | --- | --- |
| `user_state_id` | `f"{program_name}"` | App profile ID, turned into a lowercase, Windows-safe folder name. Use a fixed ID before renaming a released app. Empty disables user state. |
| `user_state_mode` | `"prompt_installed"` | Where user settings, logs, crash logs and the GUI profile are: installed is user_data_folder, portable the project folder. … |
| `user_data_folder` | `"{documents}/{program_name}"` | Installed data folder. {documents} is the user's Windows Documents folder and {program_name} a filename-safe app name. Relative paths such as "My Apps/Data" start in Documents. |

## Started while already running

| Setting | Default | What it does |
| --- | --- | --- |
| `instance_policy` | `"allow"` | "allow" start another instance "focus" show the running instance's window instead (offers a restart if it has none) "prevent" do not start … |

## Startup

| Setting | Default | What it does |
| --- | --- | --- |
| `show_splash_screen_for_no_terminal_start` | `True` | Show an animated splash until the app's first window appears. Only for starts without a terminal that are not minimized; it does not delay the app. More: MANUAL.md. |
| `splash_screen_messages` | `[ "Built with PyApp-Template launcher", ]` | A line under the app name on the splash; each start shows the next one, wrapped to at most three lines (roughly 110 characters). \[\] for none. |
| `start_with_windows` | `False` | Start automatically when this Windows user signs in. Run Setup to apply. |
| `windows_startup_launch_mode` | `"terminal"` | How to start at sign-in: "no_terminal", "terminal" or "browser". |
| `start_window` | `"normal"` | How the window starts: "normal", "minimized" or "maximized". Without a terminal, this is for the app's first window. |

## Sleep

| Setting | Default | What it does |
| --- | --- | --- |
| `prevent_sleep` | `False` | While main.py runs, prevent automatic idle sleep / display timeout. Explicit Sleep, lid actions and company policies still apply. |
| `keep_display_awake` | `False` | See `prevent_sleep`. |

## Repository and feedback

| Setting | Default | What it does |
| --- | --- | --- |
| `github_repository` | `""` | The app's repository, for problem reports, feature requests and update checks … |
| `problem_reports` | `True` | Let the people using the app open a prefilled problem report / feature request on github_repository, for example from the crash window and the jump list. False: they are left out. |
| `feature_requests` | `True` | See `problem_reports`. |

## Updates

| Setting | Default | What it does |
| --- | --- | --- |
| `check_for_app_updates` | `True` | Notify the people using the app once when github_repository has a newer release than app_version. Asks GitHub at most once a day and installs nothing by itself. Needs a GitHub repository and app_version. More: MANUAL.md. |
| `keep_on_update` | `[]` | Files and folders of the app that an app update must not replace, relative to the project folder, e.g. \["code/presets", "code/calibration\*.json"\]. Files the app does not ship are always kept. |

## GitHub Actions and Git hooks

| Setting | Default | What it does |
| --- | --- | --- |
| `github_actions` | `["leaks-main", "checks-main"]` | Workflows that Setup creates in .github/workflows. -main is for the main branch, -all for any branch … |
| `github_compilation_preset` | `[]` | Presets for "compile-...", in this order, from compilation/presets.json or modifiable_presets.json. \[\] builds nothing. |
| `git_hooks` | `["leaks"]` | Checks before each commit or push; Setup switches them on. \[\] for none. Your own hooks go in code/git_hooks. "leaks" commit: secrets and personal data in the staged changes "ruff" commit: Ruff lint and format of the staged app files "pyrefly" commit … |

## Shortcuts

| Setting | Default | What it does |
| --- | --- | --- |
| `terminal_shortcut_name` | `f"{program_name}"` | Names of the shortcuts Setup creates; "" for no such shortcut. Run Setup after a change. The one named program_name is the app's main shortcut. \<folder\> is the last folder of open_folder_path. Settings, Folder and Help also need their path below. More … |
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
| `user_settings_path` | `"..\\settings.py"` | Editable portable settings file of any type; the installed copy is in user_data_folder. Setup creates a missing settings.py from default_settings.py. "" disables the shortcut; run Setup after switching it on or off. |
| `open_folder_path` | `""` | Folder with the app's files, such as "..\\..\\captures" or "{documents}/{program_name}"; created on the first click. "" disables the shortcut; run Setup after switching it on or off. |
| `help_url_or_path` | `""` | Help page or file, also for the taskbar menu: "https://github.com/you/your-app#readme", "..\\..\\HELP.md" or a full path. "" or a missing file leaves both out. Run Setup to apply. |

## Shortcut locations

| Setting | Default | What it does |
| --- | --- | --- |
| `start_menu_shortcuts` | `True` | The project folder always gets all enabled shortcuts. Start Menu: a folder named after program_name with all enabled shortcuts |
| `desktop_shortcuts` | `[]` | Desktop, e.g. \["no_terminal"\]: "terminal", "no_terminal", "browser_terminal", "stop", "settings", "logs", "crash_logs", "open_code", "folder", "help". |

## Logging and prints

| Setting | Default | What it does |
| --- | --- | --- |
| `enable_log_for_terminal_start` | `True` | Write a log file into the folder "logs" (in user_data_folder; in portable mode in the project folder). Turn the terminal one off if the app needs a real console (TTY), because logging turns stdout/stderr into pipes |
| `enable_log_for_no_terminal_start` | `True` | Without a terminal, the log is the only place where prints end up |
| `print_prefix` | `""` | Text added before each print and input in the window. Accepts strftime codes, e.g. "%H:%M:%S \| " or "%y-%m-%d %H:%M:%S \| ". "" for none. |
| `input_prefix` | `""` | See `print_prefix`. |

## Crash logs

| Setting | Default | What it does |
| --- | --- | --- |
| `enable_crash_log` | `True` | Write the error report into the folder "crash logs" (next to "logs") after every failure and after Ctrl+C. It also has everything the app printed, if logging is on. |

## When the program ends

| Setting | Default | What it does |
| --- | --- | --- |
| `on_success` | `["close"]` | What to do after success, failure (any error or crash) and Ctrl+C, e.g. \["sound", "notify"\]; \[\] for none … |
| `on_failure` | `["sound", "to_front"]` | See `on_success`. |
| `on_ctrl_c` | `[]` | See `on_success`. |

## App windows

| Setting | Default | What it does |
| --- | --- | --- |
| `close_app_window_to_tray` | `False` | The X of the app's first window (and Alt+F4) hides it in the system tray instead of closing the app. Its tray icon restores it; Stop still ends the app. |
| `app_window_always_on_top` | `False` | Keep the app's windows above other windows; always_on_top does the same for the terminal. The jump list's "always_on_top" switches it too, and its last choice on this PC wins over these settings. |
| `app_window_title_bar` | `"dark"` | Title bar of the app's windows: "dark", "light", "windows" (follows Windows' app mode), or "" to leave it. |

## Terminal host

| Setting | Default | What it does |
| --- | --- | --- |
| `use_classic_terminal` | `True` | True: classic console. No tabs, looks more like an app, but text rendering and zoom are worse. False: Windows Terminal. Tabs, better text rendering and zoom. If it is not installed: the classic console. |

## Banner

| Setting | Default | What it does |
| --- | --- | --- |
| `show_program_name_banner` | `True` | The program name in large letters at the start of the terminal, Setup and the dev tools. |

## Terminal colors

| Setting | Default | What it does |
| --- | --- | --- |
| `terminal_bg_color` | `"0"` | Background color: 0=Black,1=Blue,2=Green,3=Aqua,4=Red,5=Purple,6=Yellow,7=White,8=Gray,9=LightBlue. "" for default |
| `terminal_text_color` | `"F"` | Text color: A=LightGreen,B=LightAqua,C=LightRed,D=LightPurple,E=LightYellow,F=BrightWhite. "" for default |

## Package sources

| Setting | Default | What it does |
| --- | --- | --- |
| `requirements_path` | `""` | A requirements file or pyproject.toml whose packages are installed in addition to "packages", e.g. "..\\requirements.txt". A package may not be in both places. The launcher only reads it. "" for none. More: MANUAL.md. |
| `dependency_groups` | `[]` | Names of \[dependency-groups\] or \[project.optional-dependencies\] to install from the pyproject.toml of requirements_path. \[\] for only the main dependencies. |
| `package_indexes` | `[]` | Package indexes to search before PyPI, in this order, as "name=url" or just the url, e.g. \["mycorp=https://pkgs.example.com/simple"\]. Never put a password or token here: this file is shared. More: MANUAL.md. |

## Where uv and Python come from

| Setting | Default | What it does |
| --- | --- | --- |
| `python_source` | `"uv_user"` | The dev tool "make-self-contained" sets these three to "local", for a folder that runs on other PCs without internet. "undo-self-contained" sets them back. \[bootstrap\] Where the app's Python comes from … |
| `uv_prefer` | `"global"` | \[bootstrap\] Which uv to use if there is a "global" one (on PATH) and a "local" one (code/pyapp/generated/uv) |
| `uv_install_if_missing` | `"global"` | \[bootstrap\] Where to install a missing uv: "global" (for your Windows user, on PATH), "local" or "never" |

## uv

| Setting | Default | What it does |
| --- | --- | --- |
| `uv_version` | `""` | \[bootstrap\] "" for the latest uv, an exact version like "0.11.32", or a range like "\>=0.9,\<1". A global uv that does not fit is not changed; a local one is installed instead. More: MANUAL.md. |
| `register_python_globally` | `True` | \[bootstrap\] For python_source = "uv_user": register the Python in Windows (py launcher) and put python3.x.exe on PATH |
| `uv_cache` | `"global"` | \[bootstrap\] Download cache: "global" (uv's per-user cache or UV_CACHE_DIR) or "local" (in code/pyapp/generated, grows) |
| `use_system_certificates` | `False` | \[bootstrap\] Use Windows' certificate store for downloads (needed behind some company proxies) |

## Arguments, environment and working folder

| Setting | Default | What it does |
| --- | --- | --- |
| `main_args` | `[]` | Arguments passed to main.py, each as a string, e.g. \["--verbose"\] |
| `main_environment` | `{}` | Environment variables set for main.py, e.g. {"MY_SETTING": "1"}. PYTHON\* variables have no effect on it. |
| `working_directory` | `""` | Working folder of main.py: "" for the main script's folder, "\<shortcut\>" for the one Windows starts the shortcut in, or an existing folder, absolute or relative to this file. Imports are unchanged. More: MANUAL.md. |

## Stopping and time limit

| Setting | Default | What it does |
| --- | --- | --- |
| `keyboard_interrupt_action` | `"interrupt"` | Ctrl+C: "interrupt" (normal KeyboardInterrupt), "ignore", or "confirm" (Windows Yes/No dialog). Stop, Ctrl+Break and Task Manager still end the app. More: MANUAL.md. |
| `stop_timeout_seconds` | `3` | Seconds an app gets to close by itself after Stop, or when instance_policy "replace" ends it. Then it is terminated. 0 terminates it at once, without cleanup. More: MANUAL.md. |
| `execution_timeout_seconds` | `None` | Longest run in seconds, for unattended runs that must not hang. The app is then stopped, which counts as a failure. None: no limit. |

## After a crash

| Setting | Default | What it does |
| --- | --- | --- |
| `restart_after_crash` | `0` | Start the app again after a crash, up to this many times in a row. 0: never. Not after Ctrl+C, Stop, a missing package or a launcher error. |
| `after_interpreter_crash_script` | `""` | Cleanup script to run once after a hard crash of the Python interpreter; absolute, or relative to this file. "" for none. More: MANUAL.md. |

## App tests and checks

| Setting | Default | What it does |
| --- | --- | --- |
| `test_runs` | `{}` | Which app tests run when, e.g. {"commit": None, "push": "smoke", "push_main": "all", "github_actions": "all"}. Suites: "smoke", "standard" (no slow tests), "slow", "all", None (off). {} keeps the usual runs of git_hooks and GitHub. Run Setup after a change. … |
| `app_test_workers` | `1` | How many app tests run at the same time (pytest only). Tests that share files, hardware or exact timing can fail in parallel, so try it first: dev run-tests --workers 4 |
| `test_python_versions` | `[]` | Also run the app tests on these Python versions in the GitHub checks, e.g. \["3.10"\], with the newest packages that "packages" allows. Try it first: dev run-tests --python 3.10 |
| `app_check_exclude_folders` | `[]` | Folders that Ruff and Pyrefly skip in the app checks, relative to the repository root, e.g. \["code/vendor"\]. |

## Problem reports and launcher updates

| Setting | Default | What it does |
| --- | --- | --- |
| `crash_report_copy_button` | `True` | The crash window offers to copy the report. It has paths and the error message, but no variable values. |
| `issue_log_lines` | `300` | How many of the app's last printed lines pyapp_api.report_issue() can include, cleaned of secrets and personal data. Kept in memory only, also when logs are off. 0: none. |
| `check_for_launcher_updates` | `False` | Tell you in Setup and the developer menu when a newer PyApp-Template release exists. Asks GitHub at most once a day and never updates anything by itself. |

## Icons

| Setting | Default | What it does |
| --- | --- | --- |
| `icon_symbol_size` | `0.6` | Size of the symbol in the corner of the shortcut and terminal icons, tile included, as a share of the icon: more than 0 and at most 1. After changing these three, run "regenerate icons.cmd" and Setup. |
| `icon_symbol_tile` | `True` | Put the symbols on a tile (icons/symbol_tile.png, which you can replace). False shows them alone. |
| `icon_symbol_tile_fill` | `0.9` | How much of the tile the symbol fills, more than 0 and at most 1 (up to the edge). |

## Taskbar jump list

| Setting | Default | What it does |
| --- | --- | --- |
| `taskbar_jump_list` | (see the file) | Taskbar right-click menu, in this order: "on", "off", or "auto" to follow the shortcut's setting. Entries whose requirements are missing are left out. Give each separator its own key, like "SEPARATOR_1". {} clears the menu. Run Setup to apply. More: MANUAL.md. |
| `jump_list_labels` | (see the file) | Titles by entry; \<folder\> works here too. "" or a missing one uses the shortcut's name without program_name, e.g. "Settings" from "\<program_name\> (Settings)". |

## Batch shortcuts and hidden files

| Setting | Default | What it does |
| --- | --- | --- |
| `generate_batch_shortcuts_for_args_launch` | `False` | Setup also creates a .cmd file per enabled shortcut in batch_shortcuts, for starts with arguments (added to main_args). Run Setup to apply. |
| `hide_root_items` | (see the file) | Windows' hidden attribute of files and folders directly in the project folder: True hides, False unhides. Applied by Setup and at every start. |

## Log details

| Setting | Default | What it does |
| --- | --- | --- |
| `keep_log_without_prints` | `False` | False: remove the log if the app printed nothing and ended successfully. True: keep it; it tells when the app ran, and for how long. |
| `log_file_name` | `"log_%Y-%m-%d_%H-%M-%S.txt"` | Names of the files in "logs" and "crash logs". Accepts strftime codes. An ID of the run is added at the end (in compiled apps a number, if the name exists). |
| `crash_log_file_name` | `"crash_log_%Y-%m-%d_%H-%M-%S.txt"` | See `log_file_name`. |
| `log_print_prefix` | `"%y-%m-%d %H:%M \| "` | Text added before each print and input in the log file (same format as print_prefix) |
| `log_input_prefix` | `""` | See `log_print_prefix`. |
| `print_postfix` | `""` | Text added in the window at the end of each printed line and after each input prompt, in the same format, e.g. " (%H:%M:%S)". "" for none. |
| `input_postfix` | `""` | See `print_postfix`. |
| `log_print_postfix` | `""` | The same in the log file |
| `log_input_postfix` | `""` | See `log_print_postfix`. |
| `traceback_link_editor` | `"vscode"` | In Windows Terminal, a click on "path:line" in a crash report opens that line in "vscode", "cursor" or "pycharm" (must be installed). "" for no links. More: MANUAL.md. |

## Sounds

| Setting | Default | What it does |
| --- | --- | --- |
| `sound_after_success` | `r"%WINDIR%\Media\notify.wav"` | Sound files for "sound" in on_success / on_failure; environment variables such as %WINDIR% work. "" for none. |
| `sound_after_failure` | `r"%WINDIR%\Media\Windows Critical Stop.wav"` | See `sound_after_success`. |

## Windows notification texts

| Setting | Default | What it does |
| --- | --- | --- |
| `windows_notification_title` | `f"{program_name}"` | Plain text. Use f-strings for program_name. These are filled in when the app ends: {outcome}, {message}, {log_path}, {crash_log_path}. Other braces stay as they are. |
| `windows_notification_message_on_success` | `f"{program_name} finished successfully."` | See `windows_notification_title`. |
| `windows_notification_message_on_failure` | `"{message}"` | See `windows_notification_title`. |

## Terminal titles

| Setting | Default | What it does |
| --- | --- | --- |
| `terminal_title` | `f"{program_name}"` | Title of the app's terminal, e.g. f"{program_name} (Terminal)" to tell it apart from the app's own windows |
| `title_after_success` | `f"[Finished] {program_name}"` | Its titles after the app ended |
| `title_after_failure` | `f"[Failure] {program_name}"` | See `title_after_success`. |
| `title_after_keyboard_interrupt` | `f"[KeyboardInterrupt] {program_name}"` | See `title_after_success`. |

## App window details

| Setting | Default | What it does |
| --- | --- | --- |
| `set_app_window_icon` | `True` | Give the app's windows the project icon (icons/icon.ico) while they have none or their GUI framework's default. An icon the app sets itself is kept. |
| `set_app_window_title` | `True` | Give them program_name as title while they have none or a default one such as "tk". A title the app sets is kept. |
| `remember_app_window_placement` | `True` | Open the app's first window where, and as large as, it was when the app last closed (remembered per PC). |
| `notify_when_hidden_in_tray` | `True` | Explain the tray icon with a notification when a window is hidden there, until it was restored from the tray once. |

## Terminal window

| Setting | Default | What it does |
| --- | --- | --- |
| `bring_to_front_on_first_print` | `False` | Bring the classic console/browser terminal forward on the app's first output (once). Hidden starts stay hidden. |
| `have_running_animation_in_taskbar` | `False` | Show a moving bar on the taskbar button while the program runs (activity, not a percentage). Without a terminal it goes on the app's own windows. |
| `wrap_terminal_output` | `True` | Wrap long output lines. False: characters at the right edge may be overwritten; the browser terminal scrolls instead and has its own switch. Log files keep the full output. |
| `windows_terminal_tab_color` | `"#3B78FF"` | Windows Terminal only: tab bar color, e.g. "#3B78FF". "" for Windows default. |
| `terminal_opacity` | `None` | Opacity of the native terminal window, text included: 1 = opaque, 0.8 = 80%; more than 0 and at most 1. None keeps the terminal's default. |
| `always_on_top` | `False` | Keep the native terminal above other windows; app_window_always_on_top does the same for the app's own windows. |
| `allow_minimize` | `True` | Classic console only. False removes the button and blocks the command in the window's menu. Windows may gray out a single button instead of removing it. |
| `allow_maximize` | `True` | See `allow_minimize`. |

## Closing a running terminal or tab

| Setting | Default | What it does |
| --- | --- | --- |
| `confirm_on_close` | `"close"` | "close" end the program (all terminals) "block" disable the console's Close command (classic console only; Stop still works) "prompt" ask before leaving the page (browser only) "hide" keep running … |

## Browser terminal

| Setting | Default | What it does |
| --- | --- | --- |
| `browser_terminal_address` | `""` | Address of the browser terminal, the same at every start. "" chooses http://\<program name\>.localhost:\<port\>; or set one, e.g. "http://127.0.0.1:8765". A private key is added to it. More: MANUAL.md. |
