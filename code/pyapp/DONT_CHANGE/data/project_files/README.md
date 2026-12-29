<p align="center">
  <img src="code/pyapp/DONT_CHANGE/data/icons/default_icon.png" width="80" alt="">
</p>

<h1 align="center">PyApp-Template</h1>

<p align="center">
  <strong>Turn a Python script into a Windows app without compiling it.</strong>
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
  <a href="https://github.com/FlorianLindinger/PyApp-Template/releases/latest">Download</a> &nbsp;·&nbsp;
  <a href="#try-the-demo">Try the demo</a> &nbsp;·&nbsp;
  <a href="code/pyapp/MANUAL.md#bring-your-own-code">Bring your own code</a> &nbsp;·&nbsp;
  <a href="code/pyapp/MANUAL.md#keep-settings-across-releases">User data</a> &nbsp;·&nbsp;
  <a href="code/pyapp/MANUAL.md#share-your-app">Share your app</a> &nbsp;·&nbsp;
  <a href="code/pyapp/MANUAL.md#update-an-app-people-already-use">Updates</a> &nbsp;·&nbsp;
  <a href="code/pyapp/MANUAL.md#settings-reference">Settings</a> &nbsp;·&nbsp;
  <a href="code/pyapp/MANUAL.md#troubleshooting">Troubleshooting</a>
</p>

Your script works on your PC. How do you give it to a colleague who has never installed Python?

With **PyApp-Template**, you send a project folder. Your colleague runs Setup once,
then starts the app from the Start menu. Setup uses [uv](https://docs.astral.sh/uv/) to get
Python and the packages you chose. No command line is needed.

You can keep a console script or use a GUI such as Tkinter or PySide6. For PySide6, an optional
[toolkit](code/pyapp/DONT_CHANGE/toolkit/README.md) gives you a ready-made window with a settings sidebar.

The source of your app stays readable and editable. If you fix a bug in `main.py`, you can send just that file.
The next launch runs the fix.

<p align="center">
  <img src="https://raw.githubusercontent.com/FlorianLindinger/PyApp-Template/media/pyapp-comparison.webp" width="880" alt="The same Tkinter demo starts without a console on both sides. Clicking Crash closes the pythonw.exe window silently. PyApp-Template shows the failing line and saves a crash report.">
</p>

## What you get

- **Setup without Python knowledge:** one double-click installs Python, the packages and the shortcuts.
- **Crash reports and logs,** even when the app has no console window.
- **A real Windows app:** your icon, notifications, a tray icon, taskbar progress and a right-click menu.
- **Settings that survive updates,** and a way back to the previous version.
- **Sharing as you like:** a ZIP, a GitHub release, an offline folder or an `.exe`.
- **Checks for you as the developer:** leaked passwords, code issues and tests, on your PC and on GitHub.

[See all features](code/pyapp/MANUAL.md#what-you-get)

## Try the demo

Start here if this is your first Windows app. You need **Windows 10 or 11 (x64)** and
internet access for the first setup. You can try the demo without installing Git or Python yourself.

1. Open the [latest release](https://github.com/FlorianLindinger/PyApp-Template/releases/latest).
   Under **Assets**, download **New app: whole template** (`PyApp-Template-<version>.zip`).
   The smaller launcher ZIP is for updating an existing project.
2. Extract the ZIP where you want the app to live. In the extracted folder, double-click
   **`Setup - run first and after folder move.cmd`**. Wait for Setup to finish.
3. Open **PyApp-Template (No-Terminal)** from the project folder or Start menu.
   You should see a small window with six buttons.

| Try this in the demo | What to look for |
| --- | --- |
| **Show a message** | A Windows dialog displays “Example message”. Close it with **OK**. |
| **Ask a question** | A dialog offers **Yes** and **No**. Either answer returns to the demo. |
| **Send a notification** | A Windows notification appears under the app’s name if notifications are enabled. |
| **Minimize to tray** | The window disappears. Click the app icon near the clock to bring it back. Check the hidden icons if needed. |
| **Open Settings** | An editor opens your copy of `settings.py`. Find `example_bool = True`. The demo lets you inspect the file, but the value has no effect on the buttons. |
| **Crash** | The demo deliberately raises an exception. Try this last to see a crash report. |

Before trying **Crash**, resize the window, close it normally and reopen it. The demo
saves its size and position. After **Crash**, open **PyApp-Template (Crash-Logs)** and
look for `RuntimeError: Deliberate crash from the example app`. The report shows the line
in [`code/main.py`](code/main.py) that raised it.

**Run Setup again after moving or renaming the project folder.** The shortcuts point to its
location on this PC.

<details>
<summary>What does Setup change on my PC?</summary>

- Setup installs uv and Python for your Windows account if needed. With the default settings,
  it can add uv and a versioned Python command to your user `PATH` and register Python with
  Windows. Apps can share the Python installation and uv’s download cache.
- Each project has its own **virtual environment**, a folder of packages that only this app
  uses. It lives in `code/pyapp/generated/.venv/`. The **lock file**, `uv.lock`, records
  the package versions so another PC can install the same ones.
- Setup creates shortcuts in the project folder and Start menu. Desktop shortcuts are optional.
  In a Git checkout it also configures the selected [Git hooks and workflows](code/pyapp/MANUAL.md#tests-and-git).

See [settings for different PCs](code/pyapp/README.md#settings-for-different-pcs) if your
organization manages Python, restricts downloads or requires a proxy.

</details>

## Make it your app

1. **Get your own copy.** Keep the folder of the demo, or use
   [Use this template](https://github.com/new?template_name=PyApp-Template&template_owner=FlorianLindinger) on GitHub.
   With [uv](https://docs.astral.sh/uv/), run `uvx pyapp-template new "My App"`. For a project that you already have, run
   `uvx pyapp-template add` in its folder.
2. **Add your code.** Replace [`code/main.py`](code/main.py) with your script and put your other files beside it in `code/`.
3. **Name the app and list its packages** in [`code/pyapp/developer_settings.py`](code/pyapp/developer_settings.py):

   ```python
   program_name = "My App"
   packages = """
   numpy
   """
   ```

4. **Run Setup again** and start **My App**. This shortcut opens a terminal, so you see what is missing.
   **My App (No-Terminal)** is for a GUI with its own window.
5. **Share it.** Send a clean ZIP of the project, or publish a release on GitHub.
   [What to include](code/pyapp/MANUAL.md#share-your-app)

## Find what you need

| I want to… | Read this |
| --- | --- |
| Start from my own project, or set the icon and shortcuts | [Bring your own code](code/pyapp/MANUAL.md#bring-your-own-code) |
| Decide where settings and saved files go | [Keep settings across releases](code/pyapp/MANUAL.md#keep-settings-across-releases) |
| Publish the app, prepare an offline PC or build an `.exe` | [Share your app](code/pyapp/MANUAL.md#share-your-app) |
| Fix a bug in an app that people already use | [Update an app](code/pyapp/MANUAL.md#update-an-app-people-already-use) |
| Add packages, check the code or run tests | [Developer tools](code/pyapp/MANUAL.md#developer-tools) |
| Send notifications or show progress on the taskbar | [Use the launcher from Python](code/pyapp/MANUAL.md#use-the-launcher-from-python) |
| Build a PySide6 window with a settings sidebar | [Toolkit](code/pyapp/DONT_CHANGE/toolkit/README.md) |
| Change how the app starts, looks or closes | [Settings reference](code/pyapp/MANUAL.md#settings-reference) |
| Solve a problem or read a crash report | [Troubleshooting](code/pyapp/MANUAL.md#troubleshooting) |
| Go step by step from the first start to a release | [Developer checklist](code/pyapp/DEVELOPER_CHECKLIST.md) |

## Apps built with it

[**Camaconda**](https://github.com/FlorianLindinger/Camaconda) is a PySide6 beam profiler.
It displays live camera images, fits the beam and tracks its size and position over time.
It uses PyApp-Template for Windows shortcuts, settings and ZIP releases.

<p align="center">
  <a href="https://github.com/FlorianLindinger/Camaconda"><img src="https://raw.githubusercontent.com/FlorianLindinger/Camaconda/main/code/src/docs/camaconda.png" width="720" alt="Camaconda showing a laser beam, a fitted profile and six live plots."></a>
</p>

Built something with PyApp-Template? [Share your app](https://github.com/FlorianLindinger/PyApp-Template/issues/new).

## License

PyApp-Template uses the [MIT license](code/pyapp/DONT_CHANGE/LICENSE.md). Before publishing
your own app, replace the placeholder in [`LICENSE`](LICENSE) with your project's license. List code
and files from others in [`THIRD_PARTY_NOTICES.md`](THIRD_PARTY_NOTICES.md).
Redistributed Python and third-party packages keep their own licenses.
