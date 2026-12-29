# PyApp-Template manual

How to turn your Python code into a Windows app, share it and keep it up to date. New here? First
[try the demo](https://github.com/FlorianLindinger/PyApp-Template#try-the-demo).

- [What you get](#what-you-get): every main feature on one page
- [Bring your own code](#bring-your-own-code): start a project, choose its name, packages, icon and shortcuts
- [Keep settings across releases](#keep-settings-across-releases): where user settings and saved files live
- [Share your app](#share-your-app): GitHub releases, ZIP files, offline PCs and executables
- [Update an app people already use](#update-an-app-people-already-use): what users see, and how to go back
- [Developer tools](#developer-tools): packages, checks, tests and the functions of `pyapp_api`
- [Settings reference](#settings-reference): every topic with its defaults
- [Troubleshooting](#troubleshooting): common problems and crash reports

## What you get

Everything works without extra code, unless the entry names `pyapp_api` or the toolkit. *Off* means that you turn it on
in [`developer_settings.py`](developer_settings.py).

**Start and install**

- [Setup](#share-your-app) installs Python and your packages. Users need no Python and no command line.
- [Locked package versions](#start-your-own-github-repository) give every PC the same packages.
- [Three ways to start](#choose-how-it-opens): with a console, without one, or in a searchable terminal in the browser.
- [Start menu and desktop shortcuts](#choose-how-it-opens), also for settings, logs, stopping the app and your help page.
- [Rules for a second start](#settings-reference): allow it, show the running window, replace it or ask.
- [Start with Windows](#settings-reference) and keeping the PC awake. *Off*
- [Offline folder](#prepare-a-folder-for-an-offline-pc) that brings Python and all packages along.
- [Company networks](README.md#settings-for-different-pcs): proxies, own package indexes and an existing Python.

**Windows integration**

- [Your icon and name](#add-your-icon-and-choose-the-main-shortcut) on windows, shortcuts, the taskbar and in Task Manager.
- [Taskbar menu](#settings-reference) with actions such as Restart, Logs and Check for updates.
- [Notifications, tray icon, taskbar progress and dialogs](#use-the-launcher-from-python) through `pyapp_api`.
- [Window size and position](#settings-reference) are remembered.

**When something fails**

- [Crash reports](#read-a-crash-report) with the failing line and the values of the variables, also without a console.
- [Logs](#where-files-live) of everything the app prints.
- [Problem reports and feature requests](#settings-reference) as prefilled GitHub forms.
- [Restart after a crash and a time limit](#settings-reference) for apps that run unattended. *Off*
- [Clean stop](#use-the-launcher-from-python): `pyapp_api.on_stop` saves work before the app ends.

**User data and updates**

- [User settings](#keep-settings-across-releases) in an editable file that updates keep.
- [Installed or portable](#where-files-live): user data in Documents or in the project folder.
- [Update notices](#what-users-see) once the app has a version and a public GitHub repository.
- [Updates from the app, and back again](#preview-install-from-a-zip-or-go-back), with a backup of replaced files.

**Share your app**

- [GitHub releases](#release-your-app): `release-app` sets the version, dates the changelog and creates the tag.
- [ZIP files](#send-a-zip-without-git) without Git or a GitHub account.
- [Windows executables](compilation/README.md) with Nuitka or PyInstaller, built on your PC or on GitHub.

**Development**

- [Developer tools](#developer-tools) for packages, Python versions, lint, types and tests.
- [Leak check](#tests-and-git) for passwords and personal data, before each commit and on GitHub.
- [GitHub checks](#tests-and-git) for code issues and failing tests.
- [Tests on older Python versions](#settings-reference) and a
  [monthly issue with newer packages](README.md#monthly-issue-with-newer-package-versions). *Off*
- [PySide6 toolkit](DONT_CHANGE/toolkit/README.md#what-it-offers): a window with a settings sidebar, fields that remember
  their values, movable tabs, background tasks and ready-made tests.
- [Linux start](fallback_start/README.md) without the launcher's Windows features.

## Bring your own code

Start with the demo, create a new project or [add the launcher to an existing one](#adapt-an-existing-project).
A console script keeps its prompts and output. If you want buttons and menus like those
in the demo, your Python code supplies the GUI.

### Choose a starting point

- **From GitHub**, choose **Use this template → Create a new repository** on
  [PyApp-Template](https://github.com/FlorianLindinger/PyApp-Template), then clone your
  new repository. This gives your app its own history.
- **From the demo**, keep the extracted folder. Save a copy of
  [`code/main.py`](../main.py) elsewhere if you want to refer to it later.
- **With [uv](https://docs.astral.sh/uv/) installed**, open a terminal in the parent folder
  and run the command below. It creates a new folder called `My App` with the demo inside.

```powershell
uvx pyapp-template new "My App"
```

Replace `code/main.py` with your script. Put your modules and resources under `code/`.
You can keep using `print()` and `input()`. Your GUI can keep its own window and event loop.
The launcher handles the environment and captures printed output.

### Adapt an existing project

If you already have a project with your Python files under `code/`, open a terminal
in the project root and run this command with uv installed.

```powershell
uvx pyapp-template add
```

It keeps your files and adds the launcher. If you start from `code/src/app.py`,
use `uvx pyapp-template add --main code/src/app.py` instead. The command looks for
`[project].dependencies` in `pyproject.toml`, then for `requirements.txt`, in the project
root or `code/`. Keep editing the list it finds. Setup may offer to import packages
from files it cannot use directly.

Both [commands](DONT_CHANGE/pyapp_tools/cli/README.md) create the Setup file.
Append `--python 3.13` to choose a Python version or `--setup` to run Setup immediately on Windows.

### Name your app and choose its packages

Open [`code/pyapp/developer_settings.py`](developer_settings.py). Change the
existing settings in place. Other settings further down use the name you choose.
This example assumes your script is `code/main.py`. If you used `add --main`, keep the
entry point it selected.

```python
program_name = "My App"
python_version = "3.14"
main_script_path = "../main.py"
```

The entry point is the file Python runs first. Its path starts in `code/pyapp/`, so
`"../main.py"` points to `code/main.py`. Choose a Python version supported by your packages.

- **For the demo**, leave `packages` empty. Tkinter comes with the default Python.
- **For your own script**, list the packages it imports, one per line inside the triple
  quotes in `packages`. For `import PIL` the package name is `Pillow`. Python’s built-in
  modules and your own files need no entry.
- **Already have a dependency list?** Use `requirements_path = "../requirements.txt"` for
  `code/requirements.txt` or `"../../pyproject.toml"` for a project at the root. Avoid listing
  the same dependency twice. [Package guide](README.md#packages)

Save the file and run Setup. You should now see shortcuts named **My App**. Start with
the terminal shortcut to check for missing packages or unexpected output.

Keep your code outside `code/pyapp/DONT_CHANGE/`. Launcher updates replace this folder.
Setup manages `code/pyapp/generated/`. Change the Python version and packages in
`developer_settings.py` or [Developer Tools](#developer-tools).

<details>
<summary>When do I need to run Setup again?</summary>

| What you changed | What to do next |
| --- | --- |
| Python code or a resource | Restart the app. |
| Packages | Start the app to install additions. Use `sync` to remove packages outside the lock. Share the updated dependency list and lock file together. |
| App name, shortcut names, taskbar menu or project location | Run Setup to refresh Windows shortcuts. |
| Icon | Run `regenerate icons.cmd`, then Setup. |
| Git hooks, test triggers or workflows | Run Setup and commit any changed workflow files. |

</details>

### Choose how it opens

| Default shortcut after renaming | When to use it |
| --- | --- |
| **My App** | A console script that prints progress or asks for input. |
| **My App (No-Terminal)** | A GUI with its own window. A splash appears while the launcher prepares the environment. |
| **My App (Browser)** | An interactive terminal in a browser tab with searchable output. The script still uses `print()` and `input()`. |
| **My App (Settings)** | Edit the active user settings. |
| **My App (Logs)** and **My App (Crash-Logs)** | Read printed output or find a crash report. |
| **My App (STOP)** | Ask running instances to close. The launcher can force them to exit after the timeout. |
| **My App (Edit-Code)** | Open the main script in an editor. |

Right-click the taskbar button for actions such as **Restart** and **Logs**. Pin the
shortcut you normally use so the running window groups with it.

<details>
<summary>Preview the browser terminal</summary>

<img src="https://raw.githubusercontent.com/FlorianLindinger/PyApp-Template/media/browser-terminal.png" width="820" alt="The browser terminal highlights five matches for fit in a measurement log and waits for an answer to Process another file?">

[Explore the browser terminal](DONT_CHANGE/browser_terminal/README.md).

</details>

### Add your icon and choose the main shortcut

Replace [`code/pyapp/icons/icon.png`](icons/icon.png) with a square PNG, ideally
at least 256 × 256 pixels. Double-click `regenerate icons.cmd` in that folder, then run Setup.
The [generator](icons/README.md) makes the shortcut icons and the terminal’s success
and failure icons from that one image.

For a GUI like the demo, you can give the no-terminal shortcut the short name and keep a
console for debugging. Change these entries in `developer_settings.py`, then run Setup.

```python
terminal_shortcut_name = f"{program_name} (Debug)"
no_terminal_shortcut_name = program_name
desktop_shortcuts = ["no_terminal"]
```

Now **My App** starts the GUI from the desktop and **My App (Debug)** opens a terminal too.
Set an unwanted shortcut’s name to `""` to leave it out.

## Keep settings across releases

Decide where user data belongs before sending the first copy. Two people can run the
same release with different preferences, window layouts and saved files.

| What belongs to whom | Where it goes |
| --- | --- |
| You choose the app name, packages, shortcuts and update behavior | [`code/pyapp/developer_settings.py`](developer_settings.py) ships with each release. |
| You supply initial user preferences | [`code/pyapp/default_settings.py`](default_settings.py) ships with each release. |
| Each user edits their own preferences | Setup creates `settings.py`. The **(Settings)** shortcut opens the active copy. |
| The app remembers window layout and other preferences | `pyapp_api.open_user_state()` stores a profile in `gui-state.json`. |
| The app writes results | `pyapp_api.data_folder()` returns the active data folder. Pass a subfolder name to create it. |

### What happens when you change a default?

The demo ships `example_bool = True`. Suppose a user sets it to `False` through **Open Settings**.
When the app runs through the launcher, `import settings` loads the defaults first, then the
user’s file. The result is `settings.example_bool == False` even after an update.

If you add a new setting to `default_settings.py`, older user files pick it up automatically.
If you change an existing default, users who already have a value keep it. You can ship new
defaults without asking anyone to replace their settings file.

If you used `uvx pyapp-template add`, the launcher leaves editable settings disabled.
To use the same arrangement, create `code/pyapp/default_settings.py`, set
`user_settings_path = "../settings.py"` and run Setup. Starting `main.py` directly uses
Python’s normal imports and bypasses the launcher's selection of the active file.

### Where files live

The table shows the default paths for an app named **My App** in a project folder.
`Documents` means the current Windows user’s Documents folder, even when redirected.

| File | Installed storage | Portable storage |
| --- | --- | --- |
| Editable settings | `Documents/My App/settings.py` | `code/settings.py` |
| GUI profile | `Documents/My App/gui-state.json` | `code/pyapp/generated/app-data/my app/gui-state.json` |
| Saved files | `Documents/My App/` | `code/pyapp/generated/app-data/my app/` |
| Output and crash reports | `logs/` and `crash logs/` in `Documents/My App/` | `logs/` and `crash logs/` in the project folder |

The default `user_state_mode = "prompt_installed"` prefers Documents. If the copies conflict,
the user chooses which to use for this run. Both remain on disk. A copy that still matches
the shipped defaults in the other location causes no settings prompt.

| `user_state_mode` | How the app chooses |
| --- | --- |
| `"prompt_installed"` or `"prompt_portable"` | Prefer the named location, ask about conflicts and fall back if it is unwritable. |
| `"prefer_installed"` or `"prefer_portable"` | Prefer the named location and fall back without asking. |
| `"installed"` or `"portable"` | Require the named location. If it cannot be written, startup fails. |

**Moving or renaming an app.** In portable mode, keep the entire project folder, including
`code/settings.py` and `code/pyapp/generated/app-data/`. When changing `program_name` after
release, keep `user_data_folder` and `user_state_id` at their old values so the new name
still finds the old data. Two project copies using the same installed folder share user data.

### How the demo remembers its window

In [`code/main.py`](../main.py), `open_user_state()` opens the profile. The demo reads
`state.values["geometry"]` when present, then saves the new geometry with `state.save()` on
normal close. Use the same profile for small preferences such as the active tab. Store
large files in a folder such as `pyapp_api.data_folder("exports")` or let the user choose a path.

If a new version changes the structure of the profile, use a schema version and a migration.
The [user-state guide](README.md#versioned-user-state) covers migration functions,
backups and restoring PySide6 windows.

## Share your app

A **release** is a named version of your app that people can download and return to later.
For a first release on GitHub, you can publish the project files. GitHub makes the ZIP for
you. Your users get the same Setup file and shortcuts you tried in the demo.

### Start your own GitHub repository

1. On [PyApp-Template](https://github.com/FlorianLindinger/PyApp-Template), choose
   **Use this template → Create a new repository**. Pick a name and choose who can see the
   code. Leave **Include all branches** unchecked to copy just the main branch.
   Skip this step if your app already has a repository.
2. **Clone** your repository, meaning download a working copy connected to GitHub. You can
   use GitHub Desktop or `git clone`. If you have been working in the demo ZIP, bring your
   source, resources, developer settings, shipped defaults and icons into the clone.
3. Give `program_name` your app’s name. Run Setup in the clone and test the shortcuts.
   Replace `README.md` with instructions for your users. This manual stays in `code/pyapp/MANUAL.md`. Tell them what the app does, what
   they need, which shortcut to start and how to recognize a successful run. Choose a
   license for your code before publishing: replace
   the placeholder in [`LICENSE`](../../LICENSE).
4. Review the files you intend to publish. A **commit** records a snapshot on your PC.
   A **push** uploads those commits to GitHub. Commit your changes and push them to your
   repository. Check the **Actions** tab for failed checks.

| Include in the release | Keep on your PC |
| --- | --- |
| Your source, resources, the Setup file and launcher | Personal settings, profiles, captured data and private credentials |
| `code/pyapp/generated/uv.lock` and `.python-version` in the same folder | `.venv/`, local Python installations, caches and `browser_terminal_key.txt` |
| Custom icons, their `auto_generated_icons.json` if present, and generated app workflows | Shortcuts, logs, crash reports, build output and local backups |

The included Git rules exclude common local files. Always check the actual list before
committing. A ZIP of your working folder can contain things Git ignores.

To show a demo without adding it to every download, follow the optional guide to
[hosting README images on a separate branch](README.md#screenshots-for-your-readme).

### Release your app

1. In the root [`CHANGELOG.md`](../../CHANGELOG.md), write what changed under `## unreleased`.
   For your first release, describe what the app can do and how to start it.
   Commit your work. [Release notes guide](DONT_CHANGE/docs/RELEASE_NOTES.md#release-of-an-app)
2. Double-click [`code/pyapp/Open Developer Tools Menu.cmd`](Open%20Developer%20Tools%20Menu.cmd).
   Type `release-app` and choose a version such as `1.0.0`.
3. Review the proposed changes. On confirmation, the tool sets `app_version`, fills in a blank
   `github_repository` when it can detect your GitHub project, dates the changelog entry and
   commits both files. It creates a **tag**, such as `v1.0.0`, that identifies that exact commit.
   Everything is still local.
4. Run the push command the tool shows. Then let it open the GitHub release form, check the
   tag and release text, and publish. If you enabled [GitHub builds](compilation/README.md#building-on-github-with-proof-of-origin),
   follow the tool’s build instructions instead. The workflow creates the release.
5. On the release page, download **Source code (zip)**. Extract it into a fresh folder
   and try Setup and a real task from that copy. Testing on another PC can catch missing
   files and dependencies that your development environment hides.

For a public release, send people your app’s release page. For a private repository,
recipients need access to download from GitHub. The built-in update checks require public
releases.

**Instructions to include with your download**

> Download **Source code (zip)** and extract it where you want to keep the app.
> Double-click **Setup - run first and after folder move.cmd**. The first run needs internet.
> Start **My App** from the Start menu. If you move the folder, run Setup again.

Replace **My App** with the actual shortcut name, including **(No-Terminal)** if that is
how users should start your GUI.

### Send a ZIP without Git

Start with a clean copy of the same template version. Copy in the files from the **Include**
column above, including the lock file and the Python version. Compress the project folder
before running it. Extract a second copy to test the ZIP, then send the original archive
with the same Setup instructions. This works without a GitHub account.

### Prepare a folder for an offline PC

1. On a connected Windows PC, start with a clean copy of the project. Open Developer Tools
   and choose `make-self-contained`. Review the proposed changes.
2. The tool puts uv, Python and the installed packages in the project. Copy **the entire
   prepared folder**, including the local environment, to the offline PC. Git normally
   leaves these files out.
3. Run Setup at the destination and test the app offline. If you add dependencies later,
   prepare the updated environment while connected.

`undo-self-contained` restores the previous Python and uv settings. Run Setup afterwards.
**Self-contained** determines where Python and packages come from. **Portable** determines
where the app saves user data. You can use either independently.

### Offer a Windows executable

Use the [compilation tools](compilation/README.md) to build with Nuitka or
PyInstaller. A single-file build lets users run the `.exe` directly. Test it outside your
project, including resources, optional imports and saving. Rebuild when you change the app
or want to include a newer launcher.

## Update an app people already use

Suppose version `1.0.0` is in use and you fix a bug. Describe the fix under `## unreleased`,
commit it and [release](#release-your-app) `1.0.1`. Keeping the same app name and storage
settings lets the new version find the existing user data.

### What users see

With `check_for_app_updates = True`, `app_version` set and `github_repository` pointing to
a public GitHub project, a folder launch checks in the background at most once a day.
A Windows notification announces each newer version once. Clicking it opens the release
page. Dismissing it leaves the current version installed. The launcher also prints the release
link. For a hidden console, look in **(Logs)**.

For an app downloaded as a ZIP, users can update from the running app.

1. Save work. Right-click the taskbar button and choose **Check for updates**.
   A terminal opens with the result, even for a GUI.
2. When a newer version is available, review the notes. Press `i` to install, `v` to choose
   another release, **Enter** to open the release page or `n` to close.
3. Review the file changes and confirm. The updater closes the app, changes the files
   and runs Setup. Start the app again and check your settings and saved work.

**Change version** also lists older releases. A Git checkout uses `git pull` for updates.
A [compiled app](compilation/README.md#version-details-and-update-check) can install
a matching executable after checking GitHub’s checksum and asking before the restart.

### Which files survive an update?

The folder updater compares the files shipped in each release with the files on this PC.

| File on the user’s PC | What the updater does |
| --- | --- |
| Editable settings and portable profile data | Protects the configured settings file and `code/pyapp/generated/app-data/`. Installed data normally lives outside the project. |
| A saved result or log whose path the release never ships | Leaves it in place. |
| A shipped file with a new version | Replaces it. A local edit is listed and backed up before replacement. |
| A file removed from the release | Removes an unchanged copy and keeps a locally modified copy. If the previous file list is unknown, it removes nothing. |
| An existing file covered by `keep_on_update` | Keeps it even if a release ships a replacement. |

If users edit presets you supply, set `keep_on_update = ["code/presets"]` **before** shipping
the version they will update from. These paths start at the project root. Reserve a separate
folder for personal files so a later release never ships a file with the same path.

**Test an update before sharing it widely.** Use a separate Windows account or a dedicated
test data folder so the test leaves your usual preferences alone. With two releases of
the demo, you can check the whole process.

1. In the older version, click **Open Settings**, set `example_bool` to `False` and save.
2. Resize the window and close it normally. Put a sample file in the app’s data folder.
3. Preview and install the newer ZIP as described below. Reopen the app and check the
   setting, window size and sample file.

### Preview, install from a ZIP or go back

From the project folder, open PowerShell. The first command shows proposed changes.
The second example previews a local ZIP. Remove `--check` to request installation.

```powershell
& ".\code\pyapp\Open Developer Tools Menu.cmd" update-app --check
& ".\code\pyapp\Open Developer Tools Menu.cmd" update-app --zip "C:\Downloads\My App.zip" --check
```

A local ZIP works without GitHub. Setup may still need internet for new packages.
If you replace files manually, back up the old folder first and keep portable settings,
profiles and saved files. A fresh extraction elsewhere starts with its own portable data.

To undo the last update, replace `--check` in the first command with `--undo`. If the
app cannot start, open the relevant `code/pyapp/generated/backups/app-…/` folder and run
**Restore this version.cmd**. Undo restores the app files. Current user settings stay in
place. An older version may be unable to read newer data. The backup also contains copies of
the settings and GUI profile available before the update. [Updater details](README.md#update-the-app)

### Update PyApp-Template itself

As the developer, use `update-launcher` to bring a new PyApp-Template version into your
own project. Commit or back up your work, review the changes, run Setup and test before
releasing your app again. Launcher checks are separate and off by default
(`check_for_launcher_updates = False`). Your users normally update only your app.

## Developer tools

Open [`code/pyapp/Open Developer Tools Menu.cmd`](Open%20Developer%20Tools%20Menu.cmd)
and type a tool name or select it by number. Choose **All tools** to see the full menu.
Close the app before changing Python or packages.

| Task | What to use |
| --- | --- |
| Inspect the installation | `status` shows the environment and shortcuts. `settings-diff` compares settings with the template defaults. |
| Find dependencies | `find-imports` scans your source and suggests packages. Review optional imports before accepting. |
| Add or remove a package | With the default package list, use `add` or `remove`. For a linked `pyproject.toml`, edit that file and run `sync`. |
| Check package versions | `list-packages` shows differences from the lock. `sync` restores locked versions and removes temporary packages. |
| Switch Python | `change-python` offers to keep or upgrade package versions. Test the app after switching. |
| Check the code | `check-ruff-pyrefly` checks lint, formatting and types. By default, type warnings are shown and errors block the check. |
| Find out why the app starts slowly | `import-times` lists the slowest imports. `startup-profile` measures the whole start. |
| Report a problem | `status --copy` copies the state of the installation without names and folders. |
| Run your tests | `test-preview` shows which tests would run. `run-tests` runs them. |

You can also run tools from PowerShell in the project folder. For example,
check the installation with this command.

```powershell
& ".\code\pyapp\Open Developer Tools Menu.cmd" status
```

### Tests and Git

Put your tests in `code/tests/`. The [developer checklist](DEVELOPER_CHECKLIST.md)
walks through writing one test and running it. For projects that use Git, Setup connects
**hooks** that run on your PC and creates **GitHub Actions** workflows that run on GitHub.

- By default a commit checks staged files for possible secrets and personal data.
- The default GitHub workflows check for leaks, code issues and failing tests on pushes
  to `main` and pull requests targeting it.
- To run a quick subset before development pushes and all automatic tests on `main`, see
  [test selection](README.md#test-selection). Configure the selection before
  adding tests that require someone to operate the app.

Run Setup after changing `git_hooks`, `github_actions` or `test_runs`. Commit the generated
workflows. If a check fails, read its first error and make sure the fix is in the files
being committed or pushed.

### Use the launcher from Python

The demo imports `pyapp_api`. You can use the same helpers in a console script or another
GUI framework. They are optional.

For a PySide6 app, the optional [toolkit](DONT_CHANGE/toolkit/README.md) includes:

- a window with a searchable settings sidebar, foldable sections and quick access to the last used settings
- number, text and file fields, sliders and lists that remember their values
- tabs that can be moved, hidden and shown again
- background tasks that keep the window responsive
- log messages shown inside the window, and a record of what blocked a hanging window
- saving files without overwriting or half-written results
- a window for live images

Its [demo](DONT_CHANGE/toolkit/README.md#what-it-offers) shows every part with the code to copy.

| Call | What it does |
| --- | --- |
| `pyapp_api.message_box("Done")` | Display a Windows message. |
| `pyapp_api.notify("Done")` | Send a notification under the app’s name. The demo calls this on a worker thread to keep the window responsive. |
| `pyapp_api.minimize_to_tray()` | Hide the window until the user clicks its tray icon. |
| `pyapp_api.set_progress(0.5)` | Show 50% progress on the taskbar. Pass `None` to clear it. |
| `pyapp_api.reset_settings()` | Back up the user’s `settings.py` and restore the defaults. Ask first, for example with `ask_yes_no()`. |
| `pyapp_api.on_stop(save_work)` | Register a short cleanup function for **STOP**. The default timeout is three seconds. |

See the [API reference](DONT_CHANGE/app_api.py) and the
[environment variables passed to your script](DONT_CHANGE/README.md#what-the-app-gets)
for version, file paths and other details.

## Settings reference

Edit [`code/pyapp/developer_settings.py`](developer_settings.py). These are the
defaults for a new template. Expand a topic to see what each setting controls. To search
all settings at once, use the [full table](DEVELOPER_SETTINGS_EXPLANATION.md).
Run `settings-diff` to see your changes and which ones need Setup.

<details>
<summary><strong>App name, version and user data</strong></summary>

| Setting and default | What it controls |
| --- | --- |
| `program_name`<br>`"PyApp-Template"` | Names the shortcuts and windows. Choose a stable name before sharing. |
| `app_version`<br>`None` | Set a version such as `"1.0.0"` for the splash, banner and update checks. `release-app` sets this for you. |
| `user_state_id`<br>`f"{program_name}"` | Identifies the portable profile. The launcher converts the name to a lowercase folder name. Set `""` to disable GUI profiles. |
| `user_state_mode`<br>`"prompt_installed"` | Select where settings, profiles and logs live. See [all six modes](#where-files-live). |
| `user_data_folder`<br>`"{documents}/{program_name}"` | Set the installed data folder. Relative paths start in Documents. |
| `user_settings_path`<br>`"..\\settings.py"` | Select the editable file in portable mode. Installed mode uses its filename in the data folder. Set `""` to disable it. |

</details>

<details>
<summary><strong>Python, packages and launch arguments</strong></summary>

| Setting and default | What it controls |
| --- | --- |
| `python_version`<br>`"3.14"` | Choose a Python version supported by your packages. `"3.14"` allows later 3.14 patches. |
| `packages`<br>No packages | List requirements one per line in the triple-quoted string. |
| `requirements_path`<br>`""` | Point to a requirements file or `pyproject.toml` relative to `code/pyapp/`. |
| `dependency_groups`<br>`[]` | Select dependency groups or optional extras from the linked `pyproject.toml`. |
| `package_indexes`<br>`[]` | List additional indexes to search before PyPI. Keep credentials out of this shared file. |
| `main_script_path`<br>`"..\\main.py"` | Choose the Python file to start, relative to `code/pyapp/`. |
| `main_args`<br>`[]` | Supply arguments as a list of strings, such as `["--verbose"]`. |
| `main_environment`<br>`{}` | Set environment variables for your script, such as `{"MODE": "demo"}`. |
| `working_directory`<br>`""` | Leave empty for the main script’s folder, use `"<shortcut>"` for the starting folder Windows supplies, or set an existing folder, absolute or relative to `code/pyapp/`. |

</details>

<details>
<summary><strong>Startup, multiple instances and sleep</strong></summary>

| Setting and default | What it controls |
| --- | --- |
| `instance_policy`<br>`"allow"` | Choose `"allow"`, `"focus"`, `"prevent"`, `"replace"` or `"ask"` when the app is already running. |
| `show_splash_screen_for_no_terminal_start`<br>`True` | Show the app name and icon while preparing a launch without a terminal. |
| `splash_screen_messages`<br>`["Built with PyApp-Template launcher"]` | Rotate through these messages, one per splash screen. |
| `start_with_windows`<br>`""` | Start the app when the user signs in: `"no_terminal"`, `"terminal"` or `"browser"`. `""` does not start it. Run Setup to apply. |
| `start_window`<br>`"normal"` | Choose `"normal"`, `"minimized"` (also skips the splash) or `"maximized"`. |
| `prevent_sleep`<br>`False` | Ask Windows to prevent idle sleep while the app runs. |
| `keep_display_awake`<br>`False` | Ask Windows to keep the display on while the app runs. |

</details>

<details>
<summary><strong>GitHub, feedback and updates</strong></summary>

| Setting and default | What it controls |
| --- | --- |
| `github_repository`<br>`""` | Set `"owner/repository"` so ZIP copies can find releases. An empty value can use a Git checkout’s `origin`. |
| `problem_reports`<br>`True` | Offer a prefilled problem report when a destination is available. |
| `feature_requests`<br>`True` | Offer a feature request form for the configured project. |
| `issue_log_lines`<br>`300` | Limit recent output available to `report_issue()`. Use `0` to omit it. |
| `check_for_app_updates`<br>`True` | Enable background notices and taskbar update actions for a versioned app. |
| `keep_on_update`<br>`[]` | List paths or patterns from the project root to protect during app updates. |
| `check_for_launcher_updates`<br>`False` | Check for new PyApp-Template releases during Setup and when opening Developer Tools. |

</details>

<details>
<summary><strong>Tests, Git hooks and builds</strong></summary>

| Setting and default | What it controls |
| --- | --- |
| `git_hooks`<br>`["leaks"]` | Select local checks. Add `"ruff"` or `"pyrefly"` for commits and `"tests"` for pushes. |
| `github_actions`<br>`["leaks-main", "checks-main"]` | Generate workflows for leaks and code checks. Use `-main` for the main branch or `-all` for all branches. Optional: compilation, and `"updates-monthly"` for an issue with newer package versions. |
| `github_compilation_preset`<br>`[]` | List build presets in order when using `"compile-main"` or `"compile-all"`. |
| `test_runs`<br>`{}` | Map triggers to test suites. See [examples for pytest and unittest](README.md#test-selection). |
| `app_test_workers`<br>`1` | Set how many pytest workers can run concurrently. Try parallel runs before making them automatic. |
| `test_python_versions`<br>`[]` | List older Python versions, such as `["3.10"]`, on which the GitHub checks run the tests too. |
| `app_check_exclude_folders`<br>`[]` | List project-relative folders to skip for Ruff and Pyrefly. |

</details>

<details>
<summary><strong>Shortcut names and destinations</strong></summary>

| Setting and default | What it controls |
| --- | --- |
| `terminal_shortcut_name`<br>`f"{program_name}"` | Name the console shortcut. Use `""` to omit a shortcut. |
| `no_terminal_shortcut_name`<br>`f"{program_name} (No-Terminal)"` | Name the shortcut that hides the console. |
| `browser_terminal_shortcut_name`<br>`f"{program_name} (Browser)"` | Name the shortcut that opens a terminal in a browser tab. |
| `open_settings_shortcut_name`<br>`f"{program_name} (Settings)"` | Name the settings shortcut. Requires `user_settings_path`. |
| `stop_shortcut_name`<br>`f"{program_name} (STOP)"` | Name the shortcut that stops running instances of this copy. |
| `open_log_folder_shortcut_name`<br>`f"{program_name} (Logs)"` | Name the shortcut to printed output. |
| `open_crash_log_folder_shortcut_name`<br>`f"{program_name} (Crash-Logs)"` | Name the shortcut to crash reports. |
| `open_code_shortcut_name`<br>`f"{program_name} (Edit-Code)"` | Name the shortcut that opens the main script in an editor. |
| `open_folder_shortcut_name`<br>`f"{program_name} (<folder>)"` | Name the folder shortcut. `<folder>` expands to the target folder’s name. |
| `open_help_shortcut_name`<br>`f"{program_name} (Help)"` | Name the shortcut to the app’s help page or file. |
| `open_folder_path`<br>`""` | Choose the folder to open. The first click creates it if missing. |
| `help_url_or_path`<br>`""` | Set a web address or a local help file. Run Setup to add the shortcut. |
| `start_menu_shortcuts`<br>`True` | Create a Start menu folder with enabled shortcuts. |
| `desktop_shortcuts`<br>`[]` | Choose which shortcuts to add to the desktop, for example `["no_terminal"]`. |
| `generate_batch_shortcuts_for_args_launch`<br>`False` | Create matching `.cmd` files in `batch_shortcuts/` for calls with arguments. |
| `hide_root_items`<br>[Default mapping](developer_settings.py) | Set which top-level project files and folders Windows hides. `False` unhides an item. |

</details>

<details>
<summary><strong>Icons and the taskbar menu</strong></summary>

| Setting and default | What it controls |
| --- | --- |
| `icon_symbol_size`<br>`0.6` | Set the fraction of icon width and height occupied by the corner symbol and tile. |
| `icon_symbol_tile`<br>`True` | Put a tile behind each corner symbol. |
| `icon_symbol_tile_fill`<br>`0.9` | Set how much of the tile the symbol fills. Regenerate icons and run Setup after icon changes. |
| `taskbar_jump_list`<br>[Default mapping](developer_settings.py) | Choose the order and visibility of right-click actions. Use `{}` to clear the menu. |
| `jump_list_labels`<br>[Default mapping](developer_settings.py) | Change the text of individual taskbar actions. |

</details>

<details>
<summary><strong>Windows, titles and the system tray</strong></summary>

| Setting and default | What it controls |
| --- | --- |
| `set_app_window_icon`<br>`True` | Use the app icon on its windows. |
| `set_app_window_title`<br>`True` | Replace a generic window title such as `tk` with the app name. Custom titles stay. |
| `remember_app_window_placement`<br>`True` | Restore the first window’s size and position. Turn off if the app manages its own layout. |
| `app_window_title_bar`<br>`"dark"` | Choose `"dark"`, `"light"`, `"windows"` or `""` to leave the title bar alone. |
| `app_window_always_on_top`<br>`False` | Keep GUI windows above other windows. |
| `close_app_window_to_tray`<br>`False` | Hide the window in the tray when the user clicks X. The tray’s Stop command still exits. |
| `notify_when_hidden_in_tray`<br>`True` | Explain where to find the hidden window with a notification. |

</details>

<details>
<summary><strong>Terminal appearance and browser behavior</strong></summary>

| Setting and default | What it controls |
| --- | --- |
| `use_classic_terminal`<br>`True` | Use the classic Windows console. Choose `False` for Windows Terminal. |
| `show_program_name_banner`<br>`True` | Show the name banner in the terminal. |
| `terminal_title`<br>`f"{program_name}"` | Set the title during a run. |
| `terminal_bg_color`<br>`"0"` | Set the console background color. `"0"` is black. |
| `terminal_text_color`<br>`"F"` | Set the console text color. `"F"` is bright white. |
| `windows_terminal_tab_color`<br>`"#3B78FF"` | Set the Windows Terminal tab color. |
| `terminal_opacity`<br>`None` | Set native terminal opacity, for example `0.8` for 80%. |
| `terminal_always_on_top`<br>`False` | Keep the native terminal above other windows. |
| `bring_to_front_on_first_print`<br>`False` | Restore the classic console or browser on the first output. |
| `have_running_animation_in_taskbar`<br>`False` | Show a moving progress indicator while the app runs. |
| `terminal_allow_minimize`<br>`True` | Allow minimizing the classic console. `False` removes the button and blocks the menu command. |
| `terminal_allow_maximize`<br>`True` | Allow maximizing the classic console, in the same way. |
| `confirm_on_close`<br>`"close"` | Use `"block"` for the classic console or `"prompt"` or `"hide"` for a browser tab. `"hide"` keeps the app running. |
| `browser_terminal_address`<br>`""` | Choose a local address and port or leave automatic. Keep the generated link and its key private. |

</details>

<details>
<summary><strong>Logs, printed output and tracebacks</strong></summary>

| Setting and default | What it controls |
| --- | --- |
| `enable_log_for_terminal_start`<br>`True` | Capture terminal output. Turn off if the script requires a real console stream. |
| `enable_log_for_no_terminal_start`<br>`True` | Save printed output even with the console hidden. |
| `enable_crash_log`<br>`True` | Save reports for failures and Ctrl+C. |
| `keep_log_without_prints`<br>`False` | Keep an empty successful run’s log with timing information. |
| `log_file_name`<br>`"log_%Y-%m-%d_%H-%M-%S.txt"` | Choose the output filename pattern. The launcher appends a run identifier. |
| `crash_log_file_name`<br>`"crash_log_%Y-%m-%d_%H-%M-%S.txt"` | Choose the crash report filename pattern. |
| `print_prefix`<br>`""` | Add text or time codes before printed output in the window. |
| `input_prefix`<br>`""` | Add text before input prompts in the window. |
| `print_postfix`<br>`""` | Append text to printed lines in the window. |
| `input_postfix`<br>`""` | Append text to input prompts in the window. |
| `log_print_prefix`<br>`"%y-%m-%d %H:%M \| "` | Prefix printed output in saved logs with a timestamp or other text. |
| `log_input_prefix`<br>`""` | Prefix input entries in saved logs. |
| `log_print_postfix`<br>`""` | Append text to printed output in saved logs. |
| `log_input_postfix`<br>`""` | Append text to input entries in saved logs. |
| `traceback_link_editor`<br>`"vscode"` | Choose the editor for source links in Windows Terminal, such as `"vscode"`, `"cursor"` or `"pycharm"`. |

</details>

<details>
<summary><strong>Stopping, timeouts and crash recovery</strong></summary>

| Setting and default | What it controls |
| --- | --- |
| `keyboard_interrupt_action`<br>`"interrupt"` | Choose how Ctrl+C behaves with `"interrupt"`, `"ignore"` or `"confirm"`. |
| `stop_timeout_seconds`<br>`3` | Allow this many seconds to close before STOP or a replacement launch forces the app to exit. |
| `execution_timeout_seconds`<br>`None` | Set a maximum run time in seconds. A timeout counts as a failure. |
| `restart_after_crash`<br>`0` | Limit automatic retries after a failure. Zero disables restarts. |
| `after_interpreter_crash_script`<br>`""` | Supply a cleanup script to run in a fresh Python process after a hard interpreter crash. |

</details>

<details>
<summary><strong>Completion, sounds and notifications</strong></summary>

| Setting and default | What it controls |
| --- | --- |
| `on_success`<br>`["close"]` | Choose actions after success. Remove `"close"` to keep a terminal open until Enter. |
| `on_failure`<br>`["sound", "to_front"]` | Choose actions after failure, for example `"sound"`, `"notify"` or `"open_crash_log"`. |
| `on_ctrl_c`<br>`[]` | Choose `"close"` or `"open_log"` after Ctrl+C, or leave empty. |
| `terminal_title_after_success`<br>`f"[Finished] {program_name}"` | Set the title after a normal exit. |
| `terminal_title_after_failure`<br>`f"[Failure] {program_name}"` | Set the title after an error. |
| `terminal_title_after_keyboard_interrupt`<br>`f"[KeyboardInterrupt] {program_name}"` | Set the title after an interruption. |
| `sound_after_success`<br>`r"%WINDIR%\Media\notify.wav"` | Choose the WAV file for a success sound. Enable `"sound"` in `on_success`. |
| `sound_after_failure`<br>`r"%WINDIR%\Media\Windows Critical Stop.wav"` | Choose the WAV file for a failure sound. |
| `windows_notification_title`<br>`f"{program_name}"` | Set the notification heading when using the `"notify"` action. |
| `windows_notification_message_on_success`<br>`f"{program_name} finished successfully."` | Set the notification text for successful runs. |
| `windows_notification_message_on_failure`<br>`"{message}"` | Set the failure text. `{message}` inserts the error message. |

</details>

<details>
<summary><strong>Python installation, uv and company networks</strong></summary>

| Setting and default | What it controls |
| --- | --- |
| `python_source`<br>`"uv_user"` | Use `"uv_user"` for a shared per-user Python, `"local"` for a project copy or `"system"` for an existing installation. |
| `uv_prefer`<br>`"global"` | Choose `"global"` or `"local"` when both copies of uv exist. |
| `uv_install_if_missing`<br>`"global"` | Choose a user installation (`"global"`), a project copy (`"local"`) or `"never"`. |
| `uv_version`<br>`""` | Request an exact uv version or a range. Leave empty for the latest when installing. |
| `register_python_globally`<br>`True` | Register the uv-managed user Python with Windows and add its versioned command to the user PATH. |
| `uv_cache`<br>`"global"` | Use the shared download cache or choose `"local"` for a cache under `generated/`. |
| `use_system_certificates`<br>`False` | Use the Windows certificate store, for example with a company proxy. |

</details>

### Setting details

What the short comments in `developer_settings.py` leave out. Settings that need no more explanation are not listed.

#### Python and packages

- **`python_version`** accepts these forms. Every version uv offers for 64-bit Windows works, from 3.8.2 on.

  | Value | Python |
  | --- | --- |
  | `""` | The newest stable version, chosen once and then kept |
  | `"3.14"` | The newest 3.14 patch |
  | `"3.14.6"` | Exactly that patch |
  | `"3.12-3.14"`, `">=3.12"` or `"3"` | Any version inside, in either order. `"3.12-3.14.2"` stops at 3.14.2. The one chosen on the first start is kept while it is inside. |
  | `"3.14t"` | The free-threaded build |
  | `"pypy@3.11"` | Any other request that uv understands |

  The dev tool `update-python` moves a kept version to a newer one.
- **`packages`** also accepts `#` comments and `--hash` options.
- **`requirements_path`**: the dev tools change only `packages`, so remove a package of this file in the file itself.
  For an existing `pyproject.toml`, best let Setup or the dev tool `package-files` copy its dependencies once. To keep
  reading it instead, use `"../../pyproject.toml"`, leave `packages` empty and edit `[project].dependencies` there.
- **`package_indexes`**: put the login in your Windows user environment, as `UV_INDEX_<NAME>_USERNAME` and
  `UV_INDEX_<NAME>_PASSWORD`. Write the name in capitals, with `_` instead of `-`.
- **`uv_version`**: if that uv cannot provide `python_version`, the newest uv is downloaded to
  `%LOCALAPPDATA%\PyApp-Template\uv` and used from then on. It is not put on PATH, so your global uv stays the default.
  `uv_install_if_missing = "never"` or an exact `uv_version` turns this off.

#### Startup and shortcuts

- **`show_splash_screen_for_no_terminal_start`**: the splash shows for at least 0.5 seconds, in parallel with the app,
  and closes at the latest 30 seconds after the app started. It begins once Python was found, needs no packages and is
  skipped if Python has no Tk.
- **`splash_screen_messages`**: a message that needs more than three lines ends with `...`. Setup and
  `show_splash_screen.bat` warn about it. The next message is remembered per PC.
- **Shortcut names**: for an app that normally starts without a terminal, use `program_name` for `no_terminal`,
  `f"{program_name} (Debug)"` or `""` for `terminal` and `""` for the browser. `<folder>` is capitalized:
  `"..\\..\\captures"` becomes `Captures`. The Settings and Folder shortcuts follow a changed path without Setup.
- **`working_directory = "<shortcut>"`**: Setup leaves "Start in" of the shortcuts empty, so a moved shortcut does not
  keep its old folder. Windows then chooses the folder, which is not always the shortcut's own. Compiled apps start in
  that folder with `""` too, and the fallback start uses the main script's folder.
- **`generate_batch_shortcuts_for_args_launch`**: the files for starts without a terminal wait until the app has started
  and can briefly show their console.

#### GitHub and tests

- **`check_for_app_updates`** compares the latest release tag, such as `v1.3.0`, with `app_version`. A click on the
  notification opens the release page. The jump list's `check_for_updates` and `change_version` need this setting too.
- **`keep_on_update`** also applies to downgrades and the dev tool `update-app`.
- **`github_actions`**
  - The leak and code checks run on pushes and pull requests, the code checks also in merge queues. Both can be started
    by hand. The code checks are skipped if they already passed with the same files; `.md` and `.rst` files do not count.
  - The compile workflow also attests the build. With `-main`, tagged commits must be in the history of `main`, and it
    can be started by hand only on `main`.
  - The leak check reads the current files and the new commits. It reads the whole history on its first run, after its
    rules change and when you start it by hand. So a leak in an old commit is not reported again on every push.
  - Choose one option per workflow. The older names `"leaks"`, `"checks"` and `"compile"` mean `"leaks-main"`,
    `"checks-main"` and `"compile-all"`.
- **`git_hooks`**: `"pyrefly"` ignores warnings and uses the app's environment. Your own hooks, such as
  `code/git_hooks/pre-commit`, run after these.
- **`test_runs`**: `"push_main"` applies to `main` and tags, `"commit_main"` replaces `"commit"` on `main`, and
  `"scheduled"` adds a weekly GitHub workflow. Mark tests with `@pytest.mark.smoke`, `.slow` or `.manual`, or name
  unittest methods `test_smoke_...`, `test_slow_...` or `test_manual_...`. Manual tests run only if you ask for them.
- **`app_test_workers`** also applies to GitHub Actions, whose slower PCs gain less.

#### Running, stopping and crashes

- **What counts as what:** success is the end of the script, `sys.exit()`, `sys.exit(0)` or `os._exit(0)`. Failure is
  everything that went wrong: an unhandled exception, a syntax error, a missing package, `sys.exit()` with another
  value, a crash of the interpreter, an end without a report such as `os._exit(1)`, or a launcher error.
- **Terminal titles and notification texts** can contain `{outcome}`, `{message}` (e.g. the error), `{exit_code}` and
  `{log_path}`. Notifications also have `{crash_log_path}`. In an f-string, write double braces:
  `f"[Failure] {program_name}: {{message}}"`. `{exit_code}` is empty after Ctrl+C, a time limit or a launcher error.
- **`"notify"`** needs Windows PowerShell and an enabled Start Menu shortcut that starts the app. Do not disturb and
  Windows' notification settings can suppress it. It has no sound of its own.
- **`restart_after_crash`** counts from each start by hand. The report shows for 3 seconds before the restart, and the
  log notes it.
- **`keyboard_interrupt_action`** does not suppress a `KeyboardInterrupt` that the app raises itself, or its own handlers.
- **`stop_timeout_seconds`**: windows get a normal close request, a console app gets Ctrl+C. With
  `pyapp_api.on_shutdown_requested`, this is the time to acknowledge the stop; cleanup then gets up to 30 more seconds.
- **`execution_timeout_seconds`** asks the app to close and terminates it after `stop_timeout_seconds`. It writes a crash
  log and triggers the failure actions.
- **`after_interpreter_crash_script`** runs in a fresh Python with the app's working folder and environment, without
  input. It receives the app's arguments and a final `crashed`, and its output goes to a `.recovery.log`. It can be
  `main.py` itself. A crash of this script starts no further recovery.
- **`main_environment`**: `PYTHON*` variables have no effect on `main.py` because it runs with `-E`.
- **`issue_log_lines`** keeps at most 1000 characters per line.

#### Taskbar jump list

- `"auto"` follows the shortcut's setting. `"on"` shows an available entry even without a shortcut.
- `report_problem` and `request_feature` need their settings and a `github_repository`. `check_for_updates` and
  `change_version` need `check_for_app_updates`, `app_version` and a GitHub repository. `help` needs `help_url_or_path`.
- `minimize_to_tray` and `always_on_top` apply to desktop windows. `restart` uses the launch mode of that taskbar button.
- Separators appear only between groups that have entries.
- Windows adds the button's own launch mode below the menu. Keep the other launch modes last, so they are next to it.

#### Terminals

- **Long lines** wrap at the edge of the window. The browser terminal's **Wrap lines** switch turns that off for wide
  tables: it then scrolls up to 1,000 columns. The browser remembers the user's choice.
- **`bring_to_front_on_first_print`** does not work in Windows Terminal, and Windows may refuse to change the focus.
- **`terminal_always_on_top`** does not take the keyboard focus repeatedly. Windows Terminal draws its own window buttons, so
  `terminal_allow_minimize` and `terminal_allow_maximize` do not apply there.
- **`confirm_on_close`**: the browser asks only after somebody used the page, also on reload, and can suppress the
  question. Closing a native console cannot be cancelled. The setting does not change `"close"` in `on_success` and
  `on_failure`, Ctrl+C, Stop or Task Manager.
- **`browser_terminal_address`**: the browser terminal needs Windows 10 1809 or newer. Its address can be bookmarked and
  works while the app runs; Setup shows it. The key is kept per PC in `pyapp/generated` and never committed. Setup also
  registers the link `<program name>://start`, which starts the app in the browser terminal.
- **`traceback_link_editor`**: newer versions of Windows Terminal ask before they open a link. To stop that, add
  `"safeUriSchemes": ["vscode", "cursor", "pycharm"]` to its settings.json.

## Troubleshooting

| What happened | What to try |
| --- | --- |
| Setup cannot download Python or packages | Check the connection and run `status`. For a company proxy, certificate error or blocked downloads, see [managed PCs](README.md#settings-for-different-pcs). |
| The shortcut stopped working after a move | Run the Setup file in the new folder. Pin the new shortcut if needed. |
| The console disappears before I can read it | Set `on_success = []` to wait for Enter. Open **(Logs)** for earlier output. By default, a successful run with no output leaves no log. |
| `ModuleNotFoundError` | Check the package name with `find-imports`. A package installed for another Python may be missing in this app’s environment. |
| The app cannot find a file | The working directory normally starts at the main script. Resolve bundled files relative to `__file__` and save results in `pyapp_api.data_folder()`. |
| A setting seems to have disappeared | Open **(Settings)** and check the actual path. Look for an older app name or a portable copy before changing defaults. |
| No update appears | Check `app_version`, `github_repository` and `check_for_app_updates`. Confirm a newer public release exists and run **Check for updates** to bypass the daily wait. |
| The app no longer starts after an update | [Restore the previous version](#preview-install-from-a-zip-or-go-back). If the launcher itself fails, use the [fallback start](fallback_start/README.md) to diagnose it. |
| Windows hides a file mentioned here | Turn on **Hidden items** in File Explorer. Setup hides some repository files by default. |

### Read a crash report

Open **(Crash-Logs)** and find the newest report. Read the exception message at the end,
then look above it for the last line in your own code. Open **(Logs)** to see what the
app printed before it failed. With Windows Terminal, a source link can open that line
in your editor.

A separate [`_variables.txt` file](DONT_CHANGE/README.md#exporting-traceback-variables)
can contain private values. The launcher saves snapshots up to 1 MB automatically and offers
to save larger ones. Keep that file private.

**Sharing a report:** the crash window can copy the report or fill it into the issue form. This text has no variable
values. Home folders, the names of the PC and the user, e-mail and IP addresses, and recognized passwords and keys are
replaced. An app can hide more, for example a customer's name:

```python
import pyapp_api

pyapp_api.hide_in_reports("Example GmbH")
```

Other private text can remain, for example in file names or error messages. Read the text before you send it. The logs
and crash logs on the PC are not changed.

### More help

[Developer checklist](DEVELOPER_CHECKLIST.md) ·
[Developer guide](README.md) ·
[Launcher internals](DONT_CHANGE/README.md) ·
[Linux fallback](fallback_start/README.md) ·
[Launcher changelog](DONT_CHANGE/CHANGELOG.md)
