# Compilation tools

Double-click **Compilation Tools.cmd** in this folder (or choose *compilation* in
`Open Developer Tools Menu.cmd`). Compilation is optional; normal app starts never use it.

Two files in this folder configure the builds. Commit them to share the same build configuration.

- [`modifiable_presets.json`](modifiable_presets.json) is the file to edit:
  - `all-windows-builds` and `all-linux-builds` apply to every build for that system: the default preset, data
    files, hidden packages and more.
  - The other entries are your own presets. They start as a copy of each standard preset.
- [`presets.json`](presets.json) has the same two entries with the standard values, and the standard presets. A value
  in `modifiable_presets.json` is used instead of the one here; remove it there to use the standard value.

Apps made before launcher 1.2.0 have `settings.json` and `linux_settings.json` instead of the `all-...` entries.
These files keep working and are used as long as they exist. To migrate, move the content of `settings.json` into
`all-windows-builds` and of `linux_settings.json` into `all-linux-builds`, then delete the old files.

The builds go to `code/pyapp/compilation/output/windows/<preset>/` and `code/pyapp/compilation/output/linux/<preset>/`,
which Git ignores. When a preset's output already exists, Compilation Tools can replace it,
build into a numbered folder (for example `nuitka-exe-2`), or cancel. Save a choice for each preset or
change it back to **Ask each time** with *compilation-rebuild* in the menu.
Saved choices are local to this checkout and apply to both Windows and Linux builds of that preset.

Direct commands replace existing builds by default. Use `--on-existing prompt`, `--on-existing number`,
or `--on-existing cancel` to change that. On Windows, `--keep` still creates a dated build folder.

- [Nuitka or PyInstaller](#nuitka-or-pyinstaller)
- [Presets](#presets)
- [Settings to supply](#settings-to-supply)
- [Commands and precedence](#commands-and-precedence)
- [What happens](#what-happens)
- [Taskbar menu](#taskbar-menu)
- [Building on GitHub, with proof of origin](#building-on-github-with-proof-of-origin)
- [Repeated builds](#repeated-builds)
- [Logs and crash reports](#logs-and-crash-reports)
- [Version details and update check](#version-details-and-update-check)
- [Splash screen](#splash-screen)
- [License texts](#license-texts)
- [Where your app saves its files](#where-your-app-saves-its-files)
- [Installing packages while the program runs](#installing-packages-while-the-program-runs)
- [Uninstalling](#uninstalling)
- [Buttons for version, source code and help](#buttons-for-version-source-code-and-help)
- [Prerequisites and validation limits](#prerequisites-and-validation-limits)
- [Linux builds](#linux-builds)

## Nuitka or PyInstaller

Each preset names its compiler with `"backend"`: `"nuitka"` (the default when it is missing) or
`"pyinstaller"`.

| | Nuitka | PyInstaller |
| --- | --- | --- |
| How | Translates the code to C and compiles it | Bundles Python, the bytecode and the packages |
| Build time | Minutes; needs a C compiler (downloads one if missing) | Seconds; no C compiler |
| Program | About the speed of Python, a little faster with LTO; code is harder to read back | Same speed as Python; bytecode is easy to extract |
| Packages | Very good; some need Nuitka plugins | The widest support through its built-in hooks |
| Single `.exe` | Unpacks on start | Unpacks on start; antivirus false alarms are more common |

Try a `pyinstaller-` preset when a Nuitka build fails or takes too long; use Nuitka for the build you ship
when speed or keeping the code private matters. Linux builds (*compile-linux*) use Nuitka.

## Presets

The default builds a single `.exe` without a console (`pyinstaller-exe`), ready to hand over. For an app that
prints or asks in a console, use `pyinstaller-exe-console`. To choose the default, change `preset` under `all-windows-builds` in **modifiable_presets.json**.
Your own presets go into the same file. It belongs to your app and survives replacing `DONT_CHANGE`. Preset names use lowercase
letters, numbers, hyphens or underscores.

What each choice means (*compilation-help* in the menu shows this too):

| Choice | Advantages | Disadvantages |
| --- | --- | --- |
| Single `.exe` (`exe`) | One file to send and to start | Starts slower, because it unpacks itself each time; virus scanners complain more often |
| Folder (`folder`) | Starts fast; fewer virus scanner false alarms | Many files: people must copy or extract the whole folder |
| No console | Only the app's own window | Prints go only into the log; `input()` fails |
| Console (`-console`) | Shows prints and errors; `input()` works | A black window beside a GUI |
| PyInstaller (`pyinstaller-`) | Builds in seconds; works with most packages without extra settings | Not faster than Python; the code is easy to extract |
| Nuitka (`nuitka-`) | Starts faster; the code is harder to read back | Builds take minutes and need a C compiler (downloaded if missing) |
| Nuitka optimized (`-optimized`) | A little faster for calculations (LTO, see below) | Builds take about twice as long; fewer explanations when something is missing |

Not sure? Use a `pyinstaller-` preset first, because it builds in seconds. A single `.exe` runs as fast as the folder
from the same compiler and only starts slower.

| Preset | Result | Comment |
| --- | --- | --- |
| `pyinstaller-exe` | Single `.exe` | The default for Windows. Fastest compile, slowest start; antivirus may flag it |
| `pyinstaller-exe-console` | Single `.exe` with a console | The same for an app that prints or asks in a console |
| `pyinstaller-folder` | Folder | Fastest compile, smallest folder |
| `pyinstaller-folder-console` | Folder with a console | The same with a console; good for finding build problems |
| `nuitka-exe` | Single `.exe` | Smallest `.exe` |
| `nuitka-exe-console` | Single `.exe` with a console | The same with a console |
| `nuitka-exe-optimized` | Single `.exe` | Fastest code, slowest compile. Try `nuitka-exe` first |
| `nuitka-folder` | Folder | Fastest start. Share the **whole `.dist` folder** |
| `nuitka-folder-console` | Folder with a console | The same with a console; the default for Linux |
| `nuitka-folder-optimized` | Folder | Fastest code, slowest compile. Try `nuitka-folder` first |

"Smallest" and "fastest" come from building the template's small example window on one PC; other apps can differ:

| | Size | Start | Build |
| --- | --- | --- | --- |
| `pyinstaller-exe` | 14.3 MB | 1.4 s | 12 s |
| `nuitka-exe` | 11.7 MB | 0.9 s | 91 s |
| `nuitka-exe-optimized` | 11.9 MB | 0.9 s | 181 s |
| `pyinstaller-folder` | 31.6 MB | 0.7 s | 12 s |
| `nuitka-folder` | 37.8 MB | 0.5 s | 73 s |
| `nuitka-folder-optimized` | 38.7 MB | 0.5 s | 155 s |

If prints of a console program appear late, e.g. because another program reads them, set `"unbuffered": true` (Nuitka).

The `-optimized` presets also use `--deployment`. Without it, a Nuitka program that cannot find a module explains which
Nuitka option adds it to the build. With it, only Python's normal error appears. This does not change the speed.

Normal Python checks and Nuitka's standard compiler/cache choices stay enabled. These are not
antivirus-safe or performance guarantees. Cleanup removes marked project output and preserves
shared compiler caches.

### Link-time optimization (LTO)

With `--lto=yes` the C compiler optimizes all of the app's code as a whole. In a small test
calculations were about 5 % faster; code that mostly waits for NumPy or the disk gains nothing, nor does the size.
`--lto=auto`, Nuitka's default, uses it only with compilers known to support it.

- **zig**, which Nuitka downloads for Python 3.13 and newer when Visual Studio is missing or has no Windows SDK,
  fails with a plain `--lto=yes`. PyApp notices it and applies LTO to the app's code only, which works.
- If a build with `--lto=yes` still fails, PyApp asks whether to build again without it. On GitHub it does so
  without asking.

### Custom presets

Choose *compilation-edit* in Compilation Tools to open `modifiable_presets.json`.
It starts with an editable `custom-<name>` copy of every preset; PyApp creates the file if it is missing.
Save your changes and press Enter in Compilation Tools to reload the list. Your presets are
listed below the standard ones; an unchanged copy builds the same as its original. Select yours by number, or use
`compile-app --preset custom-nuitka-exe`. The Linux picker shows compatible presets only: Nuitka with a console.

Use the same fields as in `presets.json`, with a distinct name for each custom preset. The
`all-...` entries and command-line overrides still apply to it.

## Settings to supply

These go into `all-windows-builds` or `all-linux-builds`:

| Setting | Value / when to change it |
| --- | --- |
| `preset` | The default preset. Windows: `"pyinstaller-exe"`; use `"pyinstaller-exe-console"` for an app that needs a console. Linux: `"nuitka-folder-console"` |
| `backend` | `null` keeps the preset's compiler; `"nuitka"` or `"pyinstaller"` overrides it |
| `mode` | `null` keeps the preset; `"standalone"` or `"onefile"` overrides it |
| `variant` | `null` keeps the preset; `"terminal"` or `"no_terminal"` overrides it |
| `jobs` | `null` lets Nuitka choose parallelism; a positive integer caps build jobs (ignored by PyInstaller) |
| `unbuffered` | `null` keeps the preset; `true` writes Python stdout/stderr immediately (Nuitka only) |
| `plugins` | Nuitka plugins, e.g. `["pyside6"]` if the app uses PySide6; otherwise empty (PyInstaller finds its hooks itself) |
| `include_packages` | Packages whose modules are loaded by names put together at runtime, e.g. `["my_plugins"]`. Normal imports are found automatically, and so are your own modules whose full name is in the code, e.g. `import_module("src.fitting")`: *compile-app* lists them as "Loaded by name". |
| `include_package_data` | Package resource data not otherwise discovered, e.g. `["my_package"]` |
| `include_data_files` | File mappings, e.g. `["assets/defaults.json=assets/defaults.json"]` |
| `include_data_dirs` | Whole data directories, e.g. `["assets=assets"]` |
| `jump_list` | `true` (default) gives the program a right-click menu in the taskbar, see [below](#taskbar-menu); `false` leaves it out |
| `logs` | `true` (default) lets the program write logs and crash reports, see [below](#logs-and-crash-reports); `false` leaves them out |
| `also_folder` | For GitHub builds and local `--release` builds: `true` builds a single `.exe` also as a folder, published as a `.zip`. It starts faster, because nothing is unpacked, and virus scanners complain less. |
| `start_test` | For GitHub builds and local `--release` builds: `true` (default) starts the finished program once for up to 30 seconds. The build fails when it crashes or ends with an error. Use `false` if your app cannot start there, e.g. without its hardware. |
| `extra_args` | Additional arguments for the preset's compiler; leave empty until a specific need appears |

Resource source paths start at `code`; destinations are inside the distribution. With
PyInstaller, `include_packages` becomes `--collect-submodules`, `include_package_data`
`--collect-data`, and the data mappings `--add-data`; a data file keeps its name there, so both
sides of an `include_data_files` mapping must end in the same file name. Do not include
unused packages/plugins. Python files and DLLs are code, not data files. In onefile builds,
`__file__` points inside the extracted payload; `sys.argv[0]` identifies the executable.
Mutable user settings should usually remain outside the bundled payload.

A PySide6 GUI with an assets folder would change only these fields in `all-windows-builds`:

```json
{
  "preset": "nuitka-exe",
  "plugins": ["pyside6"],
  "include_data_dirs": ["assets=assets"]
}
```

Keep the other fields unchanged. Do not use the PySide6 plugin unless the app uses that toolkit.
The `.exe` is named after `program_name`. The icon comes from `pyapp/icons/icon.ico`, also for the
app's windows unless it sets one itself; entry script/Python version use normal developer
settings. Advanced metadata/compiler options can go in `extra_args`. Mode, console,
output/report paths and automatic execution flags are reserved by the tool.

## Commands and precedence

The menu has one entry for each preset. Enter builds the default Windows preset. *release-build*
builds that same local preset with `--release`, which applies `start_test` and `also_folder`.
Use `compile-app --github --dry-run` to preview the presets selected for GitHub.

From a terminal in `code/pyapp`:

```bat
"Open Developer Tools Menu.cmd" compilation-help
"Open Developer Tools Menu.cmd" compilation-presets
"Open Developer Tools Menu.cmd" validate-syntax
"Open Developer Tools Menu.cmd" compile-app --dry-run
"Open Developer Tools Menu.cmd" compile-app --preset pyinstaller-folder-console
"Open Developer Tools Menu.cmd" compile-app --preset nuitka-exe --keep
"Open Developer Tools Menu.cmd" compile-app --release
"Open Developer Tools Menu.cmd" compile-app terminal --preset nuitka-exe-optimized
"Open Developer Tools Menu.cmd" clean-compilation
```

CLI mode/variant choices override settings, which override preset defaults. Extra arguments are
additive: preset, structured options, then the settings' extra arguments.
`--release` applies `also_folder` and `start_test` to the selected local preset.
`--dry-run` prints the effective command without preparing/installing an environment or compiling.

## What happens

1. Read the selected preset/settings. Invalid settings stop before environment preparation.
2. Use the project's managed Python and `main_script_path` from `developer_settings.py`.
3. Check app source syntax without executing it. The separate *validate-syntax* tool stops here.
4. Make the preset's compiler available temporarily, then run it. Nuitka analyzes imports,
   generates native code and invokes a C compiler; PyInstaller analyzes imports and bundles them.
   Plugins and explicit inclusions help find dynamically loaded packages and resource files.
5. Write artifacts (with Nuitka also an XML report) to `code/pyapp/compilation/output/windows/<preset>/` (a changed mode
   or console is added to the folder name, e.g. `nuitka-exe-optimized-terminal`).
   Remove temporary compiler packages on completion or failure. The app is **not launched**
   automatically; test it on a clean target machine.

This builds the **app entry script**, not the complete PyApp launcher. From the launcher, a Windows build gets
[logs and crash reports](#logs-and-crash-reports), the [splash screen](#splash-screen), the
[license texts](#license-texts), [version details and the update check](#version-details-and-update-check) and the
[taskbar menu](#taskbar-menu). Tray controls, the browser terminal, Stop shortcuts and developer settings are not part of it. Compilation does not protect embedded secrets.
`main_args` and `main_environment` are launch settings, not compiler options:
provide the required runtime arguments/environment when starting the executable.

## Taskbar menu

With `"jump_list": true` the program writes its own right-click menu (jump list) a few seconds after
each start. It takes the entries of `taskbar_jump_list` in `developer_settings.py` that work without
the launcher, with your `jump_list_labels` and jump list pictures (`icons/README.md`):

| Entry | In the compiled program |
| --- | --- |
| `logs`, `crash_logs` | Opens the folder of the program's [logs or crash logs](#logs-and-crash-reports), when it writes them |
| `project_folder` | Opens the folder of the `.exe` |
| `report_problem`, `request_feature` | Opens the issue form of `github_repository` in the browser |
| `check_for_updates` | Opens the newest release of `github_repository` in the browser |
| `help` | Opens `help_url_or_path` in the browser, when it is a web address (a file is not part of the build) |
| *GitHub page* | Opens `github_repository`; always above the last entry |
| *Version 1.2.0 and licenses* | Always the last entry; shows `app_version` and opens the [license texts](#license-texts) |

The GitHub entries need `github_repository` to be set: a repository only found through the git remote
could be private, so it is not built into a program you share. *compile-app* prints the entries.

Not in Nuitka's single `.exe` (it runs from a temporary folder, where Windows cannot keep a menu) and
not in Linux builds. In PyInstaller's single `.exe` the entries show the program's icon. Windows
Terminal shows its own menu; the classic console and GUI windows show the program's.

## Building on GitHub, with proof of origin

With `"compile-all"` in `github_actions` (`developer_settings.py`), Setup adds a workflow that builds
the app on GitHub's Windows runner on every pushed tag such as
`v1.2.0` and whenever you start it by hand (Actions tab → *Compile app* → *Run workflow*):

Set `github_compilation_preset` in `developer_settings.py` to a list of names from `presets.json`
or `modifiable_presets.json`. GitHub builds them in order.

```python
github_compilation_preset = ["nuitka-exe-optimized", "custom-pyinstaller-exe"]
```

The default is `[]`, which skips compilation and publishing build artifacts. Use a one-element list
to build a single preset. Commit custom presets with the settings that select them.

Use `"compile-main"` to build tags whose commits are in `main`'s history and allow manual branch
runs only on `main`. The original `"compile"` setting is an alias for `"compile-all"`.

1. Add your chosen compile option to `github_actions`, run Setup, commit `.github/workflows/pyapp-app-compile.yml`
   and push.
2. Tag a release and push the tag: `git tag v1.2.0` and `git push origin v1.2.0`.
3. The workflow builds, starts the finished program once (`start_test`), packs a folder build into
   `<repository>-v1.2.0-windows.zip`. A single-file build stays an `.exe`, and `also_folder`
   publishes both. When the workflow builds multiple presets, it adds the list position and preset
   name to each filename, such as `<repository>-v1.2.0-windows-1-nuitka-exe-optimized.exe`.
   The workflow attests each file, keeps it as a workflow artifact and adds it to the tag's release
   (created when missing).

Anyone can then check that a downloaded file was built from your repository by that workflow, and
from which commit:

```bat
gh attestation verify my-app-v1.2.0-windows.zip --repo you/my-app
```

The attestation proves where the file came from, not that its code is harmless, and it covers the
file as uploaded (an `.exe` signed afterwards changes and no longer matches). Attestations need a
public repository, or GitHub Enterprise Cloud for a private one. Nuitka builds take minutes on the
runner; in CI it may download its helpers without asking. Build with the preset locally first.

## Repeated builds

A rebuild is faster than the first build: Nuitka keeps compiled C objects in its cache
(`%LOCALAPPDATA%\Nuitka`), PyInstaller keeps its analysis of DLLs in its own cache, and uv keeps
the compiler packages in its download cache. Only the preset's output folder is emptied. To make
a rebuild faster still, use a `folder` preset while trying things out (a single `.exe` packs
everything again each time, and the `-optimized` presets take longest), and leave `jobs` at `null` (all CPU cores).
If PyInstaller ever packs an outdated file, add `"--clean"` to `extra_args` once.

## Logs and crash reports

A compiled program runs without the launcher, so with `"logs": true` it writes its own files into
`Documents\<program_name>` (into `%LOCALAPPDATA%\<program_name>` when Windows blocks Documents):

| File | Content |
| --- | --- |
| `logs\log_<date>_<time>.txt` | Everything the program printed, and errors. Only for builds without a console; not kept when the program printed nothing. |
| `crash logs\crash_log_<date>_<time>.txt` | The log with the traceback, after an error that ended the program |
| `licenses.txt` | The [license texts](#license-texts) |

- **An error that ends the main script:** a message shows the error with a button that opens the crash log. With
  `github_repository` set, *Report the problem* opens a new issue with the traceback filled in (without home
  folders, names, e-mail addresses and secrets); nothing is sent before the person submits it there. With a
  console, the traceback and the path of the crash log are printed instead.
- **Errors in button clicks, threads etc.**, after which the program continues, are only in the log.
- **Hard crashes** (an access violation in a C extension) end the program at once, so the next start saves
  the crash log and shows the message.
- The newest 50 logs and 50 crash logs are kept.

If your app sets its own `sys.excepthook`, that one is used: call the previous hook in it to keep the crash
log. In Nuitka console builds, `"unbuffered": true` shows prints at once.

## Version details and update check

Explorer shows the app's name, `app_version` and the first copyright line of your license file under
*Properties → Details* of the `.exe`. With Nuitka this needs `app_version`.

With `check_for_app_updates`, `app_version` and `github_repository` set, a program without a console asks GitHub
at most once a day for the newest release. It tells about each newer version once and offers to open the
release page; it never updates itself. Offline it shows nothing.

## Splash screen

A single `.exe` without a console unpacks itself at each start, which can take several seconds. Until
its first window opens (at most 30 seconds) it shows the splash screen of a normal start, as a
picture made during the build: icon, name, the first of your `splash_screen_messages` and
`app_version`. Turn it off with `show_splash_screen_for_no_terminal_start = False`.

With PyInstaller the loading bar moves, but there is no glow around the card; with Nuitka it is the other
way round. For a picture of your own, add `"--splash=assets/splash.png"` (PyInstaller, the path starts at
`code`) or `"--onefile-windows-splash-screen-image=assets/splash.png"` (Nuitka) to `extra_args`. It is
closed in the same way.

## License texts

A build contains other people's software, and most licenses ask you to pass their text on. *compile-app*
collects the texts of Python and of every package in the app's environment. The program saves them as
`licenses.txt` beside its logs, with the program's version and compiler at the top, and the last entry of
the taskbar menu opens them. Check the result: a
package without a text is listed with the name of its license only, and some licenses ask for more. For
example, the LGPL of PySide6 asks you to say that you use it and to let people replace it.

## Where your app saves its files

A single `.exe` runs from a temporary folder that is deleted when it ends, so files saved beside
`__file__` are lost. Use a folder of the Windows user, which also stays the same when the `.exe` is
moved or replaced:

```python
import os
import sys
from pathlib import Path

if getattr(sys, "frozen", False) or "__compiled__" in globals():  # PyInstaller or Nuitka
    SETTINGS = Path(os.environ["LOCALAPPDATA"]) / "My App"
else:
    SETTINGS = Path(__file__).parent / "local_data"
SETTINGS.mkdir(parents=True, exist_ok=True)
```

Files people want to find, such as measurements, fit better into Documents. Ask your GUI toolkit for that
folder (for example Qt's `QStandardPaths`), because `Path.home() / "Documents"` is wrong when OneDrive moved it.

## Installing packages while the program runs

For large or rarely needed packages, for example the one for a certain camera, the program can install them
itself. The PC needs internet access, but no Python:

```python
import pyapp_api

if pyapp_api.can_add_packages():
    ok = pyapp_api.add_packages("pypylon")  # takes a while: call it from a background thread
```

They can be imported right away and after every later start. They are in `%LOCALAPPDATA%\<program_name>\packages`,
together with Python's standard library (about 50 MB), because the program contains only the parts it uses itself.
Versions fit the packages the program was built with. A build with other versions ignores the folder; the next
`add_packages` installs everything again. Only packages with ready-made wheels work.

For a "Delete installed packages" button, `added_packages_size()` gives the bytes and `delete_added_packages()`
deletes them all. It returns `"next_start"` when some are in use: the next start deletes those.

## Uninstalling

For an "Uninstall…" button:

```python
if pyapp_api.can_uninstall():  # only in a compiled program
    if pyapp_api.uninstall(also=[SETTINGS / "settings.json"]):  # asks first
        window.close()  # it agreed: end the app now
```

It lists everything that will be deleted and asks; *No* is the default. Then the app ends, its `.exe` starts once
more, waits until every copy is closed, and moves the files to the Recycle Bin: the `.exe`, installed packages,
logs and licenses, and what you name in `also`. Name your app's settings there, but not people's own files. Other files in
`Documents\<program_name>`, such as measurements, stay, and the question says so. The folder of a folder build
also stays, because it could hold other files; the user gets it shown. A single `.exe` leaves a copy in the PC's
temporary folder, because Windows cannot delete a running program; people can delete it with Windows' disk cleanup.

Without the button, people delete these themselves; tell them in your README:

1. the `.exe`, or the folder of a folder build
2. `%LOCALAPPDATA%\<program_name>`: installed packages, and settings if your app saves them there
3. `Documents\<program_name>`: logs and crash logs, and whatever your app saves there

## Buttons for version, source code and help

```python
version = pyapp_api.runtime_info().app_version  # "1.2.0"; .build: "PyInstaller, single file, no console"
pyapp_api.open_github_page()  # for an "Open source" button: source code, README and license
pyapp_api.open_help()  # help_url_or_path, when it is a web address
```

They also work without compiling. People see the version without a button, too: in the last entry of the taskbar menu and in the
properties of the `.exe` (*Details*).

## Prerequisites and validation limits

The build automatically installs its compiler (Nuitka, ordered-set and zstandard, or PyInstaller)
into a disposable package directory in the PC's temp folder (`%TEMP%`; the compilation output
folder if that fails). It uses the managed app Python, with
installed app package versions constraining dependency resolution. The app's `.venv`, package
declarations and lock file are not modified. Existing build packages are reused when all of them
are already installed; those packages are never removed by the build tool.

Temporary packages are removed after success, installation/build failure or a handled Ctrl+C.
uv's download cache and shared compiler caches remain available for later builds. A forced
process kill can leave temporary files. *clean-compilation* shows the full path of
`code/pyapp/compilation/output` and asks before deleting it.
`--dry-run` and syntax validation do not install compiler packages. The first actual build
needs access to the package index unless downloads are already cached.

Nuitka still needs a supported C compiler; follow Nuitka's platform instructions (PyInstaller
needs none). This temporary
package lifecycle does not install or uninstall the system C compiler.

*compile-app* builds for Windows; *compile-linux* builds for Linux inside WSL, see the
[Linux section](#linux-builds) for setup, settings and commands.
Build on the target architecture. macOS builds are not provided.
A dry run or syntax check does not verify an executable, missing imports, runtime behavior or
packaged resources. Always test the distribution.

## Linux builds

You can build for Linux from Windows, inside WSL (Windows Subsystem for Linux).

Only your configured main script and its Python dependencies are compiled. The Windows launcher,
tray, browser console and its supervision/settings are not embedded or ported to Linux.
The resulting program runs on compatible Linux systems without a separately installed Python.
Windows-only imports and dependencies in your app still need Linux alternatives or platform guards.

To only see the app run on Linux (no build), use *test-linux* in the developer tools.

1. If Ubuntu is not installed: open an **administrator** Windows terminal and run
   `"Open Developer Tools Menu.cmd" setup-linux --install-wsl` in `code\pyapp`. Restart Windows if requested; start Ubuntu once and finish
   its user/password setup. This uses [Microsoft's WSL installation](https://learn.microsoft.com/en-us/windows/wsl/basic-commands).
2. Run *setup-linux* in Compilation Tools. This installs
   `build-essential`, `patchelf`, `python3`, `curl`, `ca-certificates`, and `git` through Ubuntu's apt;
   sudo can ask for your Ubuntu password. These build prerequisites remain installed.
3. Edit `all-linux-builds` in [`modifiable_presets.json`](modifiable_presets.json). It has the same options
   as `all-windows-builds` and is independent of it. Default: standalone folder, terminal variant. Windows-only
   options such as `--msvc`, `--mingw` and `--windows-*`, and presets without `-console`, are rejected.
   A Linux GUI app can still be built with its Qt/Tk plugins; desktop launch behavior is a separate concern.
4. Run *compile-linux* in Compilation Tools and select a Linux-compatible preset. Press `e` to open
   your own presets. The result goes to `code/pyapp/compilation/output/linux/<preset>/`.

Examples, from a terminal in `code\pyapp`:

```bat
"Open Developer Tools Menu.cmd" compile-linux --dry-run
"Open Developer Tools Menu.cmd" compile-linux --preset nuitka-exe-console
"Open Developer Tools Menu.cmd" compile-linux --mode onefile
"Open Developer Tools Menu.cmd" compile-linux --distribution Ubuntu-22.04
"Open Developer Tools Menu.cmd" setup-linux --distribution Ubuntu-22.04
```

The default WSL distribution is `Ubuntu`; `--distribution` selects another installed Ubuntu/Debian
WSL distro. Setup uses apt, so other Linux families require their own prerequisite installation.
If WSL itself is unavailable, enable the Windows Subsystem for Linux feature first.
Dry runs validate settings and print the selection; they do not start WSL, install packages or build.

The worker bootstraps [uv](https://docs.astral.sh/uv/reference/installer/) in a user-owned Linux cache
without editing shell profiles. uv obtains the `python_version` from `developer_settings.py` and
installs Linux versions of `packages` plus `requirements_path` into a disposable Linux environment.
It resolves for Linux independently of the Windows environment and Windows `uv.lock`; pin requirements
and use environment markers when different platforms need different dependencies. Requirements files
are interpreted by Linux uv, so their paths/options must be Linux-compatible. Relative paths resolve
from the code folder. Data inclusion sources are mapped from Windows to WSL automatically; destinations
should use Linux forward slashes. Other custom path-bearing extra arguments must use Linux paths.

Nuitka, ordered-set and zstandard are installed temporarily in the disposable environment, constrained
against the resolved app versions. The whole build environment is removed on success or failure/handled
interruption. A force-killed worker can leave scratch data under `~/.cache/pyapp-compilation/build-*`.
Downloaded uv, Python and package/compiler caches remain available for faster later builds.
The Windows environment and lock file are unchanged.

Compilation uses Linux storage for intermediate files. Results appear in
`code/pyapp/compilation/output/linux/<preset>/`:

- `<app>-linux-<architecture>.tar.gz`: complete standalone `.dist` folder or the onefile `.bin`.
  Transfer this archive and extract **on Linux** with `tar -xzf <archive>` to preserve executable bits
  and symlinks. For standalone mode, keep the entire extracted folder together.
- `compilation-report.xml`: Nuitka diagnostic report, also copied after a failed build if available.
- `linux-requirements.txt`: resolved app package versions before temporary build tools are added.
- `build-info.json`: build platform, architecture, requested Python version and compiler command.

Build on the **oldest Linux distribution you intend to support**: binaries linked against a newer
Linux/glibc may not run on older distributions. CPU architecture also needs to match. Onefile still
extracts its bundled components at startup; standalone avoids that extraction. Test the produced
archive on your actual target Linux systems. These tools never run your app automatically.
*clean-compilation* removes the returned Windows-side artifacts, while Linux download caches remain.

## References

[Nuitka manual](https://nuitka.net/user-documentation/user-manual.html),
[standalone before onefile](https://nuitka.net/user-documentation/use-cases.html),
[resource paths/no-console diagnostics](https://nuitka.net/user-documentation/common-issue-solutions.html),
[compiler caching](https://nuitka.net/user-documentation/tips.html).
