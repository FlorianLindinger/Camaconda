# PyApp-Template launcher changelog

What changed for people who update their apps. [Versions](README.md#versions) explains the numbers.

## unreleased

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
