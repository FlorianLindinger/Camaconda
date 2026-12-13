# TODO

always in foreground option implemented? working for guis? toggle in jumplist?

## 0. Future

- jump-list: help via help_url? And somehow at other places. Or a help md/txt?. re or abs path

code icon should be font + outline like classic meme font

better crash folder icon

should i have different labels in jumplist?

should i similar make the openers like setting and code and so on not have terminal if no problem?

shoudl i offer to take out depejdceis for pyproject?
how can i make it standalone again wihtouit app after moveing over? 

ask AI how to deal with preexsiting pyrpject in code or root folder. if i should just read it and accept as input for eg name and pacakgs i guess. and it should then refer in dev setting to those as sometihn like app name = "see pyproject.toml" and so on for common files that do that

how to deal with pyreflyy and ruff needing changes if someone has them in tomls or pyprojects?

add easy way for custom folder icon. maybe replaceable png like for base

can i dissoble camacondas pyproject toml fully in dev settings. should i auto do that with a tool? should i prompt to dissoble?

"""
Answer n to the seek question. Setup remembers an answer only when every question in that run got y or n; Enter on any one of them means all of them are asked again next time. With all answered, Setup records the files in code/pyapp/generated/package_files_seen.json and doesn't ask about them again until pyproject.toml changes.

There is a catch: that file is per PC. It's git-ignored, like the rest of generated/ except uv.lock and .python-version. On any other clone, including a user's PC where Setup runs for the first time, the same questions come up again. There's no setting today to turn them off for everyone.

There are two ways to fix that in the template:

Commit the answers: keep the file with paths relative to the project instead of absolute ones, and stop ignoring it, like uv.lock. Your "n" then applies to every clone, and the questions come back only when pyproject.toml changes.
A setting: for example package_file_offers = False in developer_settings.py, which turns Setup's package-file questions off completely. The dev tool package-files would still let you run them by hand.
I'd go with option 1. It keeps the helpful first-time questions for a new migration, but nobody gets asked a second time.

Should I build option 1 in the template and copy it into Camaconda: commit the package-file answers with paths relative to the project?
"""

do i have run app tests pre commit hook?

## 1. Release validation and publishing

- Ask AI if it can improve presentation somewhere
- Ask AI if all tests are reasonable and if tests are missing
- Ask AI in end for big review
- Ask AI to remove backwards compatibility

**Manual tests that no automated test covers:**
- Test compilation
- Test auto update
- Click a Windows notification and its "Open log" / "Open crash log" buttons (only checked as XML
  that Windows accepted).
- A clean PC: Windows Sandbox (built into Windows 11 Pro; on Home use a VM) has no Python, uv or Git.
  Download the zip, run Setup, start every shortcut. Also a new app made from the template and
  first use by someone else.
- A user name with non-ASCII characters or a space, a project inside a OneDrive-synced Documents
  folder (Files On-Demand, file locks during sync), and a moved and a copied project folder.
- A company-locked PC if you can get one: PowerShell Constrained Language Mode or blocked script
  execution (the notification helper and the toast fail), AppLocker, a proxy that needs
  `use_system_certificates`.
- Windows 10 (claimed to work, untested).
- Pin a shortcut to the taskbar, crash the app, check it stays on the pin; then move the folder,
  run Setup, re-pin.
- Silent crash while minimized (no earlier prints, then an exception): `bring_to_front_after_failure`
  restores the window.
- Setup, start twice (second start fast), Stop on the example window (closes by itself),
  Logs/Settings/Edit main.py shortcuts, the `status`, `change-python` and `make-self-contained` dev
  tools, a failing `main.py` (black window, traceback, "(no Terminal)" grouping).
- The developer settings' appearance.
- Every browser-terminal button: labels, icons, order, touchpad resizing.
- Every dev and launcher tool.
- Linux (WSL: the test suite, and "Start without launcher --LINUX.sh").
- Every error handling path (build errors into files), including no-terminal starts with a custom
  GUI and without a GUI.
- The Git report button.
- Ctrl+click a frame's `path:line` in a crash report in Windows Terminal (`traceback_link_editor`):
  does Windows Terminal open `vscode://` / `pycharm://` links, or only http, https and file?
- `app_update_repository`: a real release newer than `app_version` shows one notification; its click
  opens the release page.

**Before tagging:**
- Review all READMEs.
- Fix the cut-off home folder path in the "Before" row of `taskbar-comparison.png`.
- Reset `CHANGELOG.md`.
- Tag the release on GitHub (v1.0.0, semantic versioning), update the repository description

## 2. Documentation & READMEs

- Have jump list as readme screenshot. Or I guess all in gif
- Trim the README: move most of "Common settings" (taskbar, minimize-to-tray and notification
  paragraphs) to `docs/RUNTIME_OPTIONS.md`; cut the long "Building your app" paragraph about working
  folders and the second traceback image; trim the comparison table to about 10 rows.
- Screenshots/GIF: shortcut icons, terminal appearance, taskbar grouping, colored traceback.
- Comparison image: launcher batch, terminal and Tkinter default icon and name, versus only my app
  on the taskbar.
- README mentions:
  - Workflows and tools; automatic package mapping for missing imports.
  - Why no compilation: code can't be inspected or changed, antivirus triggers, slow start, hard to
    share in Git, licensing, large files to transfer, slow first run when compiling on the user's PC.
  - No terminal needed for debug runs; log and crash log automatically.
  - Quick installation with uv compared to classic pip.
  - No Python or uv installation needed; fast Python version switch.
  - Robust against global Python changes (own installation and local venv).
  - Plug-and-play license and `.gitignore` rules.
  - Small launcher; portable folder (including the local venv).
  - Better tracebacks without the launcher's wrapper frames.
  - `settings.py` with a shortcut to it.
  - Automatic shortcuts, also on the desktop and in the Start Menu, with automatic icons; good icons
    from one PNG, including variants for the different shortcuts.
  - Name and icon change on success and failure (terminal), with their own icons.
  - As compatible as possible with restrictive company-managed Windows.
  - Deliberately short launcher names against the Windows path length limit in deep folders.
  - The icon on the opened terminal, which normally isn't possible when the terminal should stay
    open on a crash (shortcut to cmd).
  - Invisible background app with log, crash log and Stop button.
  - GUI windows grouped with the starter on the taskbar automatically; otherwise an app ID would
    have to be baked into the shortcut, which is not trivial.
  - "Fully reviewable code, no black box"; uv (shared cache, portable mode).
