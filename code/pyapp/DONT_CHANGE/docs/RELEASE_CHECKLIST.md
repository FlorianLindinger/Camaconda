# Launcher release checklist

Keep release guidance in `docs`, linked from the launcher README: it describes the release process;
`pyapp_tools` contains the commands that perform it. Copy this checklist into the release notes
or an issue for each candidate. Record **passed**, **failed**, or **not run** with evidence;
an automated pass does not replace the desktop checks below.

Candidate commit: __________  Version: __________  Date/tester: __________
Windows version: __________  Python versions: __________  WT/browser versions: __________
Evidence (command output, logs, screenshots): __________

Run commands from the repository root in PowerShell. Use the project's configured environment:

```powershell
$releasePython = '.\code\pyapp\generated\.venv\Scripts\python.exe'
$releaseTools = '.\code\pyapp\DONT_CHANGE\pyapp_tools\src'
```

## Evidence and reruns

- Run the full checks once, on the final version. Until then run `check_quick` and the checks of the parts that a
  change affects, for example `test_compilation_presets` for the compiler or `test_clean_windows` for Setup.
- Run focused checks while fixing issues. Keep full logs in the report directory or CI.
  Group the report, job links, VM evidence and artifact hashes by candidate.
- Read the summary first, then the relevant part of a failed check's log. Expand as needed.
  Report meaningful progress with links to the evidence.
- Prefer job watchers or completion events. Otherwise check long CI, compiler and VM jobs
  about once a minute, sooner if input or intervention is likely. Work independently or wait.
- `check_all --failed` repeats only what did not pass and takes the other results over if the code is the same.
- Repeat failed checks, checks whose inputs changed and all reruns required below.
  Record which results you reuse and why. A merge with the same Git tree can reuse source
  checks if the environment and test conditions still match. Verify the release archive by
  hash and repeat download and VM checks whenever their input archive changes.

## 1. Prepare the candidate

- [ ] Review the diff, intentional default changes in both developer-settings files, and
  `CHANGELOG.md`. Check compatibility registrations and the protected baseline.
- [ ] Add new main features to "What you get" in `code/pyapp/MANUAL.md` and remove what is gone.
- [ ] Commit the intended files. Record `git rev-parse HEAD` and `git status --short`.
  Run the release checks from a clean checkout of that commit, so local preferences cannot
  affect the evidence. Keep experimental settings changes in a disposable copy.
- [ ] Run `git fetch --tags`: the Windows test compares the startup time with the newest version tag.
- [ ] Run `& $releasePython "$releaseTools\check_all.py"` and save the complete HTML report
  directory. Require no failed or omitted stages.
  This includes Ruff lint/format, strict Pyrefly, repository/leak/changelog checks, regressions,
  the slow tests, `test_all_pythons`, `test_fresh_clone`, `test_new_app`, `test_update`, the [Windows 11 VM](../pyapp_tools/README.md#clean-windows-11)
  and all compilation presets. Prepare the VM snapshot before the first full check.

## 2. Validate installation and supported Pythons

- [ ] From the `check_all` output, record the Python versions `test_all_pythons` used and any
  platform skips. `test_fresh_clone` must pass the fresh Setup, hidden launch/output log, Python
  error, hard crash, offline restart, moved-folder restart and refreshed shortcuts; it tests
  committed files in a temporary clone.
- [ ] Check the online and offline guest logs for successful dependency recovery, portable
  Setup with all adapters disabled, concurrent starts, Stop and child process cleanup.
  Review the screenshots for window layout, grouping, the jump list, notifications and Windows'
  security warning for the downloaded Setup.

## 3. Check the desktop

About 45 minutes. The table lists what must be checked, the steps below it how. The
[window lifecycle rules](WINDOW_LIFECYCLE.md) say what should happen; record unsupported options separately.

| Host | Required manual check | Result/evidence |
| --- | --- | --- |
| Classic console | Normal and maximized minimize-to-tray cycles; restore removes icon and preserves placement; start minimized; allowed/hidden caption buttons and close policy | |
| Dedicated Windows Terminal | Same tray/placement checks; no other WT window/tab affected; configured alpha and always-on-top | |
| Both native hosts | Finish while hidden: success/failure with foreground off/on, Ctrl+C, automatic close, missing-module recovery; animation clears, green/red highlight and flash match settings | |
| Both native hosts | Restart Explorer while hidden in a disposable desktop/session (the Windows VM test does this for the app GUI); window becomes accessible and no stale tray icon remains | |
| Browser terminal | Input, Ctrl+C, resize, logs, completion title/icon, close/prompt/hide policies and browser notification permission | |
| No terminal / app GUI | Logs, failure report, Stop and configured completion notifications; native terminal controls do not alter the app GUI | |

### Prepare a test app

1. Copy the template to a new folder without its `.git` folder, e.g. `D:\Release Test`.
2. Add this at the end of the copy's `code\pyapp\developer_settings.py`. The own name keeps the copy's
   shortcuts and notifications apart from your other apps:

   ```python
   program_name = "Release Test"
   on_success = ["highlight", "notify"]
   on_failure = ["sound", "to_front", "highlight", "notify"]
   use_classic_terminal = True  # False for the second round
   ```

3. Keep a copy of `code\main.py` (the example window), then replace it with:

   ```python
   import time

   while True:
       command = input("Enter: go on, e: end, x: crash, de / dx: the same after 10 seconds > ")
       if command.startswith("d"):
           time.sleep(10)  # time to hide the window
       if command.endswith("x"):
           raise RuntimeError("Test crash")
       if command.endswith("e"):
           break
   ```

4. Run Setup in the copy. Run it again after changing the settings.

### Both terminals

Do these steps with `use_classic_terminal = True`, then again with `False`. For the second round, first
open another Windows Terminal window with two tabs: nothing below may change it.

| Do | Expect |
| --- | --- |
| Start the app. Right-click its taskbar button, **Minimize to tray**. Click the tray icon. | One notification that explains the tray icon. The window returns to the same place and size, and the tray icon disappears. |
| Maximize the window and repeat. | It returns maximized. |
| Type `e`. Start again and type `x`. Start again and press Ctrl+C. | The window stays open. Title, icon and taskbar color show success (green) or failure (red), with a notification. Ctrl+C gives neither. |
| Type `de`, then minimize to the tray within 10 seconds. | A notification; the window stays hidden and the tray icon brings it back. |
| The same with `dx`. | The window comes back by itself (`"to_front"` in `on_failure`). Windows may refuse the foreground, above all for Windows Terminal; then the tray icon or taskbar must still reach it. |
| Minimize to the tray. In Task Manager, right-click **Windows Explorer**, **Restart**. | The window comes back by itself, without a leftover tray icon. |
| Put `import not_installed_xyz` at the top of `main.py` and start. Remove it afterwards. | The launcher names the missing package and offers what to do. |
| Set `start_window = "minimized"` and start. | The window starts minimized and opens normally from the taskbar. |
| Set `terminal_opacity = 0.8` and `terminal_always_on_top = True` and start. | The window is slightly transparent and stays above other windows. |
| Add `"close"` to `on_success`, start and type `e`. | The window closes by itself; the notification still appears. |

Remove the settings of the last three rows before going on.

### Browser terminal and example window

| Do | Expect |
| --- | --- |
| Start the **(Browser)** shortcut. Type something, resize the browser window, then type `e`. | Text wraps to the new width; the tab's title and icon show the result. |
| Start it again and press Ctrl+C. Start it again and close the tab. | Ctrl+C ends the app and the page says so. Closing the tab leaves no process of the app in Task Manager. |
| Put the example `main.py` back. Start the **(No-Terminal)** shortcut and click every button, **Crash** last. | Each button does what it says. The crash shows a report, and **(Crash-Logs)** has the file. |
| Start it again and use the **(STOP)** shortcut. | The window closes, and nothing is left in Task Manager. |

Afterwards delete the folder and the "Release Test" entries in the Start Menu.

### Notifications and monitors

- [ ] Check notification text, tray recovery instructions and repeated minimize notices with
  Windows notifications enabled. With Do not disturb/notifications disabled, verify recovery
  still works and diagnostics explain blocked completion notifications. The Windows VM test does this
  with notifications turned off, for an app window. For **Do not disturb** and the terminals: turn it on
  in the notification center, repeat the first step of "Both terminals" and one `de`.
- [ ] Check multi-monitor placement/DPI and keyboard restore/focus. A simulated `TaskbarCreated`
  regression is useful evidence, but does not replace the real Explorer restart above. The Windows VM
  test changes the scaling to 150 % on one screen, so only the second monitor is left. How: move the
  window to a second monitor, ideally with another scaling, and repeat the first two steps of "Both
  terminals". It must return to that monitor, and typing must reach it without a click.

## 4. Build and verify the release artifact

- [ ] Compare the GitHub Actions in the workflows with their newest releases and update old ones, after reading
  what changed in a new major version. Apps get them with the launcher, so they need no Dependabot. In Git Bash:

  ```bash
  git grep -h "uses:" -- "*.yml" | sed "s/.*uses: *//" | sort -u | while read -r action; do
    echo "$action  newest: $(gh api "repos/${action%@*}/releases/latest" --jq .tag_name)"
  done
  ```

- [ ] Run `& $releasePython "$releaseTools\release.py" patch` (or the intended `minor`, `major`,
  or explicit version). Use the full checks; `--quick` is for iteration. The tool changes the
  version, changelog and protected baseline, creates a ZIP, and does not commit or publish.
- [ ] Review and commit those release changes. Record the final commit, rerun sections 1 and 2
  on it, and repeat desktop checks if anything besides release metadata changed.
- [ ] Save the clean Windows evidence directory printed by the versioned release run.
  Compare its SHA-256 with `Get-FileHash` on the ZIP you plan to publish.
- [ ] From a clean checkout of that final commit, compare the ZIP with all tracked launcher files.
  Run `& $releasePython "$releaseTools\release.py" --verify-zip $zip` with `$zip` set to the
  full path of the candidate. Install it into a disposable
  existing project, run Setup and verify its code, settings, environment and shortcuts survive.
- [ ] Test the published ZIP on a fresh Windows 11 VM with **Smart App Control on** (Windows
  Security, App & browser control; it can only be turned on in a new installation). The Windows
  VM test covers the same steps in Edge without it, from a local server. Download the ZIP from
  GitHub with a browser, extract it with Explorer and record what Windows shows for
  `Setup - run first and after folder move.cmd` (SmartScreen, a security warning, or blocked).
  After Setup, `code/pyapp/Open Developer Tools Menu.cmd`, `code/pyapp/icons/regenerate icons.cmd`
  and `code/pyapp/fallback_start/Start without launcher.cmd` must open without a warning (Setup
  removed the download mark), and every shortcut must start. See
  [the steps](#smart-app-control-step-by-step).
- [ ] Write the release text with [RELEASE_NOTES.md](RELEASE_NOTES.md): the update steps belong into every
  release. Attach the launcher ZIP and the full template ZIP.
- [ ] Record remaining limitations and every **not run** item before publishing the exact
  tested commit and artifact. Any subsequent code change creates a new candidate.
- [ ] After the pull request is merged into `main`, and before the next commit on `dev`, move `dev` forward. Otherwise
  GitHub shows it as behind by the merge commit of every release:

  ```bash
  git switch dev
  git fetch origin
  git merge --ff-only origin/main
  git push origin dev
  ```

### Smart App Control step by step

Smart App Control may block downloaded `.cmd` files completely, and Setup is one.

1. Use a new Windows 11 installation, e.g. in a new VM; leave the VM of the automated test unchanged.
   **Windows Security, App & browser control, Smart App Control** must say **On**, not **Evaluation**.
2. Upload the ZIP as a GitHub pre-release such as `v1.0.0-rc1`. Everyone can see it, so call it a test.
3. Download it with Edge and extract it with Explorer. Git, shared folders and other unpackers may lose
   the download mark that Windows checks.
4. Double-click `Setup - run first and after folder move.cmd` and take a screenshot.
5. If Setup runs, open the files named above and every shortcut.

| What Windows does | What to do |
| --- | --- |
| No warning, or one with **Run anyway** | Passed. Describe the warning in the README. |
| Blocks Setup | Right-click the ZIP, **Properties**, **Unblock**, extract it again and retry. |
| Works after **Unblock** | Put that step at the top of the README and the release notes. |
| Still blocked | Record it as a known limitation. Do not tell users to turn Smart App Control off. |

## Publishing the CLI on PyPI

The CLI has the same version as the template release (`2.4.0` for `v2.4.0`). Publish it after every
GitHub release, even if the CLI did not change.

1. Check that `release.bat` set `[project].version` in [the CLI configuration](../pyapp_tools/cli/pyproject.toml)
   to the new version.
2. After the GitHub release is published, and only when authorized to publish, manually run
   [Publish the command pyapp-template on PyPI](https://github.com/FlorianLindinger/PyApp-Template/actions/workflows/pyapp-template-publish-command.yml)
   on `main`. Running it on `dev` tests the build and skips upload.
3. Smoke-test the published version in a temporary directory, e.g.
   `uvx --from "pyapp-template==2.4.0" pyapp-template new "PyPI Smoke" --no-setup`.
   Check the unpacked launcher version too. The CLI downloads the latest GitHub template release.
