# Compilation tools

Double-click **Compilation Tools.cmd** in this folder (or choose *compilation* in
`Open Developer Tools Menu.cmd`). Compilation is optional; normal app starts never use it.

This folder holds only settings: `settings.json` (which preset to build), `presets.json` (the
presets) and `linux_settings.json` (the Linux build). They belong to your app; commit them.
The builds go to `code/pyapp/compilation/output/windows/<preset>/` and `code/pyapp/compilation/output/linux/<preset>/`,
which Git ignores. Each build replaces the previous build of the same preset completely, so no
old file stays behind; `--keep` builds into a new folder with the date and time instead.

- [Nuitka or PyInstaller](#nuitka-or-pyinstaller)
- [Presets](#presets)
- [Settings to supply](#settings-to-supply)
- [Commands and precedence](#commands-and-precedence)
- [What happens](#what-happens)
- [Taskbar menu](#taskbar-menu)
- [Building on GitHub, with proof of origin](#building-on-github-with-proof-of-origin)
- [Repeated builds](#repeated-builds)
- [Prints, crashes and faulthandler in a compiled program](#prints-crashes-and-faulthandler-in-a-compiled-program)
- [Prerequisites and validation limits](#prerequisites-and-validation-limits)
- [Linux builds](LINUX.md)

## Nuitka or PyInstaller

Each preset names its compiler with `"backend"`: `"nuitka"` (the default when it is missing) or
`"pyinstaller"`.

| | Nuitka | PyInstaller |
| --- | --- | --- |
| How | Translates the code to C and compiles it | Bundles Python, the bytecode and the packages |
| Build time | Minutes; needs a C compiler (downloads one if missing) | Seconds; no C compiler |
| Program | Faster code, smaller with LTO; code is harder to read back | Same speed as Python; bytecode is easy to extract |
| Packages | Very good; some need Nuitka plugins | The widest support through its built-in hooks |
| Single `.exe` | Unpacks on start | Unpacks on start; antivirus false alarms are more common |

Try `pyinstaller` when a Nuitka build fails or takes too long; use Nuitka for the build you ship
when speed or keeping the code private matters. Linux builds (*compile-linux*) use Nuitka.

## Presets

Edit **settings.json** to choose the default; edit **presets.json** to customize/add presets.
Both belong to your app and survive replacing `DONT_CHANGE`. Preset names use lowercase
letters, numbers, hyphens or underscores.

| Preset | Result | Use |
| --- | --- | --- |
| `development` | Console + standalone folder; unbuffered Python output | Integrating packages/resources and diagnosing failures |
| `standalone` | Console + standalone folder | Recommended first distribution; copy the **whole `.dist` folder** |
| `onefile` | Console + single executable | Convenience distribution after standalone works; extracts its payload on startup |
| `gui` | Standalone folder without a console | A GUI app that handles its own diagnostics |
| `onefile-gui` | Single executable without a console | The usual way to hand over a GUI app |
| `small` | Console + standalone folder without docstrings, asserts and test tools | A smaller folder |
| `release` | Console + standalone folder, `--deployment`, LTO where the C compiler supports it | The build you ship |
| `release-gui` | Like `release`, without a console | The build you ship for a GUI app |
| `pyinstaller` | PyInstaller: console + folder | Quick builds without a C compiler |
| `pyinstaller-gui` | PyInstaller: folder without a console | Quick GUI builds; fewer antivirus false alarms than one file |
| `pyinstaller-onefile-gui` | PyInstaller: single executable without a console | Quick GUI handover; antivirus may flag it |

Normal Python checks and Nuitka's standard compiler/cache choices stay enabled. These are not
antivirus-safe or performance guarantees. Cleanup removes marked project output and preserves
shared compiler caches.

## Settings to supply

| Setting | Value / when to change it |
| --- | --- |
| `preset` | Start with `"standalone"`; use `"gui"` for an app that needs no console |
| `backend` | `null` keeps the preset's compiler; `"nuitka"` or `"pyinstaller"` overrides it |
| `mode` | `null` keeps the preset; `"standalone"` or `"onefile"` overrides it |
| `variant` | `null` keeps the preset; `"terminal"` or `"no_terminal"` overrides it |
| `jobs` | `null` lets Nuitka choose parallelism; a positive integer caps build jobs (ignored by PyInstaller) |
| `unbuffered` | `null` keeps the preset; `true` writes Python stdout/stderr immediately (Nuitka only) |
| `plugins` | Nuitka plugins, e.g. `["pyside6"]` if the app uses PySide6; otherwise empty (PyInstaller finds its hooks itself) |
| `include_packages` | Packages loaded dynamically, e.g. `["my_plugins"]`; normal imports are analyzed automatically |
| `include_package_data` | Package resource data not otherwise discovered, e.g. `["my_package"]` |
| `include_data_files` | File mappings, e.g. `["assets/defaults.json=assets/defaults.json"]` |
| `include_data_dirs` | Whole data directories, e.g. `["assets=assets"]` |
| `jump_list` | `true` (default) gives the program a right-click menu in the taskbar, see [below](#taskbar-menu); `false` leaves it out |
| `extra_args` | Additional arguments for the preset's compiler; leave empty until a specific need appears |

Resource source paths start at `code`; destinations are inside the distribution. With
PyInstaller, `include_packages` becomes `--collect-submodules`, `include_package_data`
`--collect-data`, and the data mappings `--add-data`; a data file keeps its name there, so both
sides of an `include_data_files` mapping must end in the same file name. Do not include
unused packages/plugins. Python files and DLLs are code, not data files. In onefile builds,
`__file__` points inside the extracted payload; `sys.argv[0]` identifies the executable.
Mutable user settings should usually remain outside the bundled payload.

A PySide6 GUI with an assets folder would change only these fields in the shipped settings:

```json
{
  "preset": "gui",
  "plugins": ["pyside6"],
  "include_data_dirs": ["assets=assets"]
}
```

Keep the other fields unchanged. Do not use the PySide6 plugin unless the app uses that toolkit.
The icon comes from `pyapp/icons/icon.ico`; entry script/Python version use normal developer
settings. Advanced metadata/compiler options can go in `extra_args`. Mode, console,
output/report paths and automatic execution flags are reserved by the tool.

## Commands and precedence

From the menu, *compile-app* asks which preset to build. From a terminal in `code/pyapp`:

```bat
"Open Developer Tools Menu.cmd" compilation-presets
"Open Developer Tools Menu.cmd" validate-syntax
"Open Developer Tools Menu.cmd" compile-app --dry-run
"Open Developer Tools Menu.cmd" compile-app --preset development
"Open Developer Tools Menu.cmd" compile-app --preset gui --keep
"Open Developer Tools Menu.cmd" compile-app no_terminal --preset onefile
"Open Developer Tools Menu.cmd" clean-compilation
```

CLI mode/variant choices override settings, which override preset defaults. Extra arguments are
additive: preset, structured options, then the settings' extra arguments.
`--dry-run` prints the effective command without preparing/installing an environment or compiling.

## What happens

1. Read the selected preset/settings. Invalid settings stop before environment preparation.
2. Use the project's managed Python and `main_script_path` from `developer_settings.py`.
3. Check app source syntax without executing it. The separate *validate-syntax* tool stops here.
4. Make the preset's compiler available temporarily, then run it. Nuitka analyzes imports,
   generates native code and invokes a C compiler; PyInstaller analyzes imports and bundles them.
   Plugins and explicit inclusions help find dynamically loaded packages and resource files.
5. Write artifacts (with Nuitka also an XML report) to `code/pyapp/compilation/output/windows/<preset>/` (a changed mode
   or console is added to the folder name, e.g. `gui-onefile-terminal`).
   Remove temporary compiler packages on completion or failure. The app is **not launched**
   automatically; test it on a clean target machine.

This builds the **app entry script**, not the complete PyApp launcher. Logging, tray controls,
the browser terminal, recovery, Stop shortcuts and developer settings are not automatically
embedded. A compiled GUI needs its own diagnostics. Compilation does not protect embedded secrets.
`main_args` and `main_environment` are launch settings, not compiler options:
provide the required runtime arguments/environment when starting the executable.

## Taskbar menu

With `"jump_list": true` the program writes its own right-click menu (jump list) a few seconds after
each start. It takes the entries of `taskbar_jump_list` in `developer_settings.py` that work without
the launcher, with your `jump_list_labels` and jump list pictures (`icons/README.md`):

| Entry | In the compiled program |
| --- | --- |
| `project_folder` | Opens the folder of the `.exe` |
| `report_problem`, `request_feature` | Opens the issue form of `github_repository` in the browser |
| `check_for_updates` | Opens the newest release of `github_repository` in the browser |
| `help` | Opens `help_url_or_path` in the browser, when it is a web address (a file is not part of the build) |

The GitHub entries need `github_repository` to be set: a repository only found through the git remote
could be private, so it is not built into a program you share. *compile-app* prints the entries.

Not in Nuitka's single `.exe` (it runs from a temporary folder, where Windows cannot keep a menu) and
not in Linux builds. In PyInstaller's single `.exe` the entries show the program's icon. Windows
Terminal shows its own menu; the classic console and GUI windows show the program's.

## Building on GitHub, with proof of origin

With `"compile-all"` in `github_actions` (`developer_settings.py`), Setup adds a workflow that builds
the app on GitHub's Windows runner with the preset in `settings.json`, on every pushed tag such as
`v1.2.0` and whenever you start it by hand (Actions tab → *Compile app* → *Run workflow*):

Use `"compile-main"` to build tags whose commits are in `main`'s history and allow manual branch
runs only on `main`. The original `"compile"` setting is an alias for `"compile-all"`.

1. Add your chosen compile option to `github_actions`, run Setup, commit `.github/workflows/pyapp-app-compile.yml`
   and push.
2. Tag a release and push the tag: `git tag v1.2.0` and `git push origin v1.2.0`.
3. The workflow builds, packs a folder build into `<repository>-v1.2.0-windows.zip` (a single-file
   build stays an `.exe`), signs a build provenance attestation for it, keeps it as a workflow
   artifact and adds it to the release of that tag (created when missing).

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
a rebuild faster still, use `standalone` or `pyinstaller` while trying things out (onefile packs
everything again each time, and `release` uses LTO), and leave `jobs` at `null` (all CPU cores).
If PyInstaller ever packs an outdated file, add `"--clean"` to `extra_args` once.

## Prints, crashes and faulthandler in a compiled program

A compiled program runs without the launcher: no log, no crash log, no crash window.

- **Prints:** with a console they appear as usual; `development` adds unbuffered output, so prints
  show at once even when the program crashes right after. Without a console (`gui`, `*-gui`) prints
  go nowhere: write your own log file, e.g. with `logging` into `%LOCALAPPDATA%`.
- **Hard crashes** (an access violation in a C extension): neither compiler has a documented
  switch for Python's `faulthandler`. Turn it on at the top of your main script:

  ```python
  import faulthandler
  import sys

  if not faulthandler.is_enabled():  # the launcher already points it at its log
      if sys.stderr is not None:  # with a console
          faulthandler.enable()
      else:  # without one: into a file, kept open for the whole run
          faulthandler.enable(open("crash.txt", "a", encoding="utf-8"))
  ```

  The `is_enabled()` check matters: under the launcher, enabling it again would send hard-crash
  tracebacks away from the launcher's log and crash report.

## Prerequisites and validation limits

The build automatically installs its compiler (Nuitka, ordered-set and zstandard, or PyInstaller)
into a disposable package directory in the PC's temp folder (`%TEMP%`; the compilation output
folder if that fails). It uses the managed app Python, with
installed app package versions constraining dependency resolution. The app's `.venv`, package
declarations and lock file are not modified. Existing build packages are reused when all of them
are already installed; those packages are never removed by the build tool.

Temporary packages are removed after success, installation/build failure or a handled Ctrl+C.
uv's download cache and shared compiler caches remain available for later builds. A forced
process kill can leave temporary files; *clean-compilation* deletes `code/pyapp/compilation/output`.
`--dry-run` and syntax validation do not install compiler packages. The first actual build
needs access to the package index unless downloads are already cached.

Nuitka still needs a supported C compiler; follow Nuitka's platform instructions (PyInstaller
needs none). This temporary
package lifecycle does not install or uninstall the system C compiler.

*compile-app* builds for Windows; *compile-linux* builds for Linux inside WSL, see the
[Linux compilation guide](LINUX.md) for setup, settings and commands.
Build on the target architecture. macOS builds are not provided.
A dry run or syntax check does not verify an executable, missing imports, runtime behavior or
packaged resources. Always test the distribution.

References: [Nuitka manual](https://nuitka.net/user-documentation/user-manual.html),
[standalone before onefile](https://nuitka.net/user-documentation/use-cases.html),
[resource paths/no-console diagnostics](https://nuitka.net/user-documentation/common-issue-solutions.html),
[compiler caching](https://nuitka.net/user-documentation/tips.html).
