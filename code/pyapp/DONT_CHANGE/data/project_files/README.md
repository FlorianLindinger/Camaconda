<p align="center">
  <img src="code/pyapp/DONT_CHANGE/data/icons/default_icon.png" width="80" alt="">
</p>

<h1 align="center">PyApp-Template</h1>

<p align="center">
  <strong>Share Python apps on Windows without a build step.</strong>
</p>

<p align="center">
  <a href="https://github.com/FlorianLindinger/PyApp-Template/actions/workflows/pyapp-template-fresh-clone.yml?query=branch%3Amain">
    <img alt="PyApp Template Fresh Windows setup" src="https://img.shields.io/github/actions/workflow/status/FlorianLindinger/PyApp-Template/pyapp-template-fresh-clone.yml?branch=main&amp;label=Fresh%20Windows%20setup">
  </a>
  <a href="https://github.com/FlorianLindinger/PyApp-Template/releases/latest"><img alt="Newest release" src="https://img.shields.io/github/v/release/FlorianLindinger/PyApp-Template"></a>
  <a href="https://pypi.org/project/pyapp-template/"><img alt="pyapp-template on PyPI" src="https://img.shields.io/pypi/v/pyapp-template?logo=pypi&amp;logoColor=white"></a>
  <a href="#try-the-demo"><img alt="Windows 10 or newer" src="https://img.shields.io/badge/Windows-10%2B-0078D4"></a>
  <a href="code/pyapp/README.md"><img alt="Python 3.8 or newer" src="https://img.shields.io/badge/python-3.8%2B-3776AB?logo=python&amp;logoColor=white"></a>
  <a href="code/pyapp/DONT_CHANGE/LICENSE.md"><img alt="License: MIT" src="https://img.shields.io/badge/license-MIT-blue"></a>
  <a href="https://github.com/astral-sh/uv"><img alt="uv" src="https://img.shields.io/endpoint?url=https://raw.githubusercontent.com/astral-sh/uv/main/assets/badge/v0.json"></a>
  <a href="https://github.com/astral-sh/ruff"><img alt="Ruff" src="https://img.shields.io/endpoint?url=https://raw.githubusercontent.com/astral-sh/ruff/main/assets/badge/v2.json"></a>
  <a href="https://github.com/facebook/pyrefly"><img alt="Pyrefly" src="https://img.shields.io/endpoint?url=https://pyrefly.org/badge.json"></a>
</p>

<p align="center">
  <a href="#try-the-demo">Try the demo</a> &nbsp;·&nbsp;
  <a href="#bring-your-own-code">Bring your own code</a> &nbsp;·&nbsp;
  <a href="#share-your-app">Share your app</a> &nbsp;·&nbsp;
  <a href="#release-your-app">Release your app</a> &nbsp;·&nbsp;
  <a href="#apps-built-with-it">Apps built with it</a> &nbsp;·&nbsp;
  <a href="code/pyapp/README.md">Developer guide</a>
</p>

You wrote a script that checks a weekly export for missing measurements. A colleague wants to
run it every Friday. They need a button to click, and you still want to adjust the checks
on Thursday afternoon.

With **PyApp-Template**, you share the project folder. Your colleague runs Setup once, then
starts the tool from the Start menu. You can send a fix by replacing a single Python file.
The next launch runs the new code.

<p align="center">
  <img src="code/pyapp/DONT_CHANGE/data/readme_resources/before-and-after.svg" width="880" alt="Before and with PyApp-Template. Start: a batch file needs Python on every PC; the template gives your icon in the Start menu and a splash. Run: a shortcut, a terminal and a tk window on the taskbar; the template shows one App Name button with a menu for Logs, Restart and Report a problem. Crash: the window vanishes with its error; the template keeps the traceback on screen, marks the button [Failure] and saves a crash log. Share: manual install steps; the template needs only the copied folder and one Setup run.">
</p>

## Why use it?

| What you need | What the template handles |
| --- | --- |
| A tool anyone on the team can start | Setup installs uv if needed, then uses it to prepare Python and the app’s packages. Users don’t need Python installed or any command-line experience. |
| Consistent dependencies across PCs | Each app has its own environment. Share `uv.lock` to use the same package versions and choose the Python version your code supports. |
| A tidy desktop | Pin the shortcut to keep the running app under one taskbar icon with your app’s name. A GUI can run with its console hidden. |
| A way to diagnose a failed run | Even with the console hidden, the launcher saves printed output. If the script crashes, it shows the traceback and writes a crash report. |

This works well for internal tools, lab software and desktop utilities that change often.
The launcher requires Windows, and anyone with the folder can read the source. If you need
an executable, the project also includes [optional build tools](code/pyapp/compilation/README.md).
The template is tested every month against the newest uv and Python.

## Try the demo

Start on **Windows 10 or 11 (x64)** with internet access for the first setup.

1. Download `PyApp-Template-<version>.zip` from the [latest release](https://github.com/FlorianLindinger/PyApp-Template/releases/latest) and extract it
   into the folder where you want the app to live.
2. Double-click **`Setup - run first and after folder move.cmd`**. Setup prepares the
   environment and creates shortcuts in the project folder and the Start menu.
   Windows may ask once whether to run the downloaded file: choose **Run**. To avoid the question,
   right-click the ZIP before extracting it, choose **Properties** and tick **Unblock**.
3. Open **PyApp-Template (No-Terminal)**. In the example window, click **Show a message**
   to try a Windows dialog.
4. To see what a user gets when something breaks, click **Crash** in the demo. This deliberately
   raises an exception. Open **PyApp-Template (Crash-Logs)** to find the saved report.

Run Setup again if you move or rename the project folder. In a Git checkout, Setup also
configures the hooks and GitHub workflows selected in `developer_settings.py`.

With [uv](https://docs.astral.sh/uv/) installed, you can create the example app in a new
folder called `My App` with one command.

```
uvx pyapp-template new "My App"
```

Omit the name to use `App built with PyApp-Template` for both the app and its folder.
Run the generated Setup file when ready, or pass `--setup` to run it immediately on Windows.
Use `--python 3.13 --packages pandas PySide6` to choose what Setup installs.
You can also [add the launcher to an existing project](#adapt-an-existing-project).

**For a new app on GitHub,** open the [repository](https://github.com/FlorianLindinger/PyApp-Template), choose **Use this template → Create a new
repository** and clone your new repository. It starts without the template's history. Clone
PyApp-Template itself only to work on the template.

## Bring your own code

The [developer checklist](code/pyapp/DEVELOPER_CHECKLIST.md) lists every step, from the first start to
Git, tests with pytest and releases. The short version:

Replace [`code/main.py`](code/main.py) with your script. You can keep your existing GUI
framework or run a console program. The launcher handles setup and logging either way.

In [`code/pyapp/developer_settings.py`](code/pyapp/developer_settings.py), edit the existing
settings in place. The example below names the app **Weekly Report** and adds pandas for
reading CSV files.

```python
program_name = "Weekly Report"
python_version = "3.14"
packages = """
pandas
"""
```

Save the file and run Setup again to install pandas and create the **Weekly Report** shortcuts.

| Shortcut | Use it for |
| --- | --- |
| **Weekly Report** | A script that prints progress or asks for input in a console |
| **Weekly Report (No-Terminal)** | A desktop app with its own window |
| **Weekly Report (Browser)** | An interactive console with searchable output in a browser tab |

<details>
<summary>Preview the browser terminal</summary>

<p>
  <img src="code/pyapp/DONT_CHANGE/data/readme_resources/browser-terminal.png" width="820" alt="A measurement script in the browser terminal with five search matches highlighted and a prompt to process another file.">
</p>

The script still reads from `input()` and writes with `print()`.
[Explore the browser terminal](code/pyapp/DONT_CHANGE/browser_terminal/README.md).

</details>

### Check a CSV file

Paste this into `code/main.py`. It counts rows with at least one missing value and shows
the result in a Windows dialog.

```python
from pathlib import Path
from tkinter.filedialog import askopenfilename

import pandas as pd
import pyapp_api

filename = askopenfilename(title="Choose a report", filetypes=[("CSV files", "*.csv")])
if filename:
    path = Path(filename)
    data = pd.read_csv(path)
    incomplete = data.isna().any(axis=1).sum()
    summary = f"{path.name}\nRows with missing values — {incomplete:,} of {len(data):,}"
    print(summary)
    pyapp_api.message_box(summary)
```

Launch **Weekly Report (No-Terminal)** and choose a UTF-8 CSV file with a header row.
Save the sample below as `weekly.csv` to try it. The dialog should report **1 of 3**.

```csv
sample,temperature
A,20.1
B,
C,21.4
```

Open **Weekly Report (Logs)** to find the same summary. The launcher captures `print()`
even when the console is hidden.

### Adapt an existing project

Install [uv](https://docs.astral.sh/uv/), then run this command from the project folder.
Your Python files must be in a folder named `code`. The command preserves existing files.

```
uvx pyapp-template add
```

Run the generated Setup file when ready, or pass `--setup` to run it immediately on Windows.

[All options](code/pyapp/DONT_CHANGE/pyapp_tools/cli/README.md).

- **Keep your entry point.** If the script lives at `code/src/app.py`, set
  `main_script_path = "../src/app.py"`. Paths in the developer settings are relative to
  `code/pyapp/`.
- **Reuse your dependencies.** The command above finds `requirements.txt` and `pyproject.toml` by itself. Without it,
  for `code/requirements.txt`, set
  `requirements_path = "../requirements.txt"` and leave `packages` empty. For a root
  `pyproject.toml`, use `"../../pyproject.toml"` to read `[project].dependencies`.
- Use `code/pyproject.toml` for tool settings only (Ruff, Pyrefly, pytest). Name, version and
  packages belong in `developer_settings.py`.
- **Give users their own settings.** Put options such as the report directory in
  [`code/pyapp/default_settings.py`](code/pyapp/default_settings.py). Read the editable copy with
  `import settings`. The **(Settings)**
  shortcut opens that file.
- **Add your icon.** Replace `code/pyapp/icons/icon.png`, run `regenerate icons.cmd` in the
  same folder, then run Setup. See the [icon guide](code/pyapp/icons/README.md).

Keep your code outside `code/pyapp/DONT_CHANGE/`. Launcher updates replace that folder.

### Choose when to test

In `code/pyapp/developer_settings.py`, use `test_runs` to run a few tests before a push and
the full suite on main and in GitHub Actions. Run Setup to apply hook and workflow changes.
Open Developer Tools → **run-tests** to run a suite yourself.
See [test selection](code/pyapp/README.md#test-selection) for pytest and unittest examples.

## Keep settings across releases

Choose `user_state_mode` in `code/pyapp/developer_settings.py`. The default, `"prompt_installed"`, uses
installed storage unless the installed and portable settings or GUI profiles differ.
`"prompt_portable"` defaults to portable storage and asks about the same differences.
Setup creates an editable `settings.py` from the shipped `code/pyapp/default_settings.py`.
Installed mode uses `Documents/<program_name>` by default. Change `user_data_folder` to choose
another folder. On Linux the default is `~/.local/share/<program_name>`.
For files your app saves, use `pyapp_api.data_folder()`. See the [user-state guide](code/pyapp/README.md#versioned-user-state) for all modes.

## Share your app

**For a PC with internet access**, share a Git checkout or a ZIP of the tracked project
files. Include `uv.lock` and `.python-version` from `code/pyapp/generated/`, plus
`auto_generated_icons.json` if you generated custom icons. Leave out your local `.venv`,
logs and shortcuts. The recipient extracts or clones the project and runs Setup once.

**For an offline PC**, start with a clean copy on a connected machine. Open
`code/pyapp/Open Developer Tools Menu.cmd`, choose `make-self-contained` and follow the prompts.
Copy the entire prepared folder, including its local Python and packages, then run Setup on
the target PC. Git normally skips those local files. `undo-self-contained` switches back.

**For the next update**, send the changed files or have your colleague pull the latest commit.
For package changes, include the updated dependency declarations and lock file. The launcher installs
new dependencies at the next start. Use `sync` in the developer tools to remove obsolete packages.

## Release your app

**Your repository is the release.** No build step is needed: for every release, GitHub offers the
committed files as **Source code (zip)**. Your local `.venv`, logs and uncommitted changes are not in it.

1. Describe the changes under `## unreleased` in `CHANGELOG.md` and commit your work.
2. Open the developer tools and choose `release-app`. It sets `app_version`, dates the changelog entry,
   commits both and adds a tag such as `v1.2.0`. It uploads nothing. It also fills in an empty
   `github_repository`, which a downloaded copy needs to find newer releases.
3. Push with the command it shows, then publish the release in the GitHub form it opens.

People download the ZIP, extract it and run Setup. The app tells them about newer releases
(`check_for_app_updates`). In a private repository, only people with access can download the ZIP, and
update checks do not work.

**Updates.** The taskbar menu has *Check for updates (v1.2.0)*, which shows a new release and installs it after `i`, and
*Change version (v1.2.0)*, which lists all releases, also older ones. Both show the installed version. Only files your releases contain are replaced or removed. Settings, saved
data, logs and added files stay in installed and portable mode, and the previous version can be restored.
See [update-app](code/pyapp/README.md#update-the-app).

- By hand: do step 2 yourself, including `github_repository`, then choose **Releases → Draft a new release** on GitHub.
- For the text, use the [release notes template](code/pyapp/DONT_CHANGE/docs/RELEASE_NOTES.md#release-of-an-app).
- For an `.exe`, let GitHub [build it for each tag](code/pyapp/compilation/README.md#building-on-github-with-proof-of-origin).
  Set `github_compilation_preset` in `developer_settings.py` to list the standard or custom presets for those builds.
- If others contribute code, add a `.github/CONTRIBUTING.md` with how to run the tests and what a pull
  request needs.

## Apps built with it

**[Camaconda](https://github.com/FlorianLindinger/Camaconda)** is a live laser beam profiler for the lab: it shows camera
images, fits the beam and plots its size and position over time. It uses PySide6, its own icon and settings, tests on
GitHub and releases as a ZIP.

<p align="center">
  <a href="https://github.com/FlorianLindinger/Camaconda"><img src="https://raw.githubusercontent.com/FlorianLindinger/Camaconda/main/code/src/docs/camaconda.png" width="720" alt="Camaconda with a camera image of a laser beam, its fit, and six live plots."></a>
</p>

Did you build one too? [Tell us about it](https://github.com/FlorianLindinger/PyApp-Template/issues/new), and it can be added here.

## Help and reference

For startup issues, choose `status` in the developer tools to check Python, packages and shortcuts.

- [Developer checklist](code/pyapp/DEVELOPER_CHECKLIST.md) · Everything to do, from the first start to a release.
- [Developer tools](code/pyapp/README.md#developer-tools) · Manage packages, change Python and run tests.
- [Launcher guide](code/pyapp/DONT_CHANGE/README.md) · Follow a launch from the shortcut to the crash report.

### The pyapp_api helpers

Add `import pyapp_api` to your script. The [API reference](code/pyapp/DONT_CHANGE/app_api.py)
documents each function.

| Call | What it does |
| --- | --- |
| `pyapp_api.set_progress(0.5)` | Show 50% progress on the Windows taskbar. |
| `pyapp_api.notify("Report ready")` | Send a Windows notification under your app's name. |
| `pyapp_api.on_stop(save_work)` | Call your `save_work` function when someone clicks **Stop**. |

### Talking to the launcher

The launcher passes the app name, version and file paths through
[environment variables](code/pyapp/DONT_CHANGE/README.md#what-the-app-gets).
Use a fallback such as `os.environ.get("PROGRAM_NAME", "Weekly Report")` if you also run
the script directly.

## License

The [launcher](code/pyapp/DONT_CHANGE/LICENSE.md) and the other files of the
template use the MIT license. Before publishing your app, replace the placeholder in [`LICENSE.md`](LICENSE.md) with your project’s license.
