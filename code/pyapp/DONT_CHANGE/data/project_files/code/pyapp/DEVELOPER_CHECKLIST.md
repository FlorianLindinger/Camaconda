# Developer checklist

Start with [First start](#1-first-start). Copy the checklist into your notes and tick off what you need.

For a first small change, run the app, change one thing and try it again.
Then [check the code](#5-check-the-code-with-ruff-and-pyrefly),
[write one test](#6-add-tests) and commit your work. You can add automatic checks later.

- [1. First start](#1-first-start)
- [2. Make it yours](#2-make-it-yours)
- [3. Choose how it behaves](#3-choose-how-it-behaves)
- [4. Set up Git and GitHub](#4-set-up-git-and-github)
- [5. Check the code with Ruff and Pyrefly](#5-check-the-code-with-ruff-and-pyrefly)
- [6. Add tests](#6-add-tests)
- [7. Before you share it](#7-before-you-share-it)
  - [Windows code signing](#optional--sign-the-windows-executable)
  - [Publishing to PyPI](#optional--publish-a-python-package-on-pypi)
- [8. For each release](#8-for-each-release)
- [9. Now and then](#9-now-and-then)

## Find your way around

The **project folder** contains `README.md`, `code/` and `Setup - run first and after folder move.cmd`.
All paths below start there unless stated otherwise.

| I want to… | Where to go |
| --- | --- |
| Change what the app does | Edit [`code/main.py`](../main.py) and your own modules in `code/`. |
| Change the app name, Python version, packages or shortcuts | Edit [`code/pyapp/developer_settings.py`](developer_settings.py). Read the comments above the setting and save the file. |
| Run a named tool like `status` | Double-click [`code/pyapp/Open Developer Tools Menu.cmd`](Open%20Developer%20Tools%20Menu.cmd) and choose the number next to the tool. |
| Apply shortcut, Git hook or workflow changes | Double-click the Setup file in the project folder again. |

Prefer typing commands? In File Explorer, open the project folder, type `powershell` in
the address bar and press **Enter**. Try this command in the window that opens.
Replace `status` with another [developer tool](README.md#developer-tools) and its arguments.

```powershell
& ".\code\pyapp\Open Developer Tools Menu.cmd" status
```

## 1. First start

- [ ] **Try the example first** if you started with a fresh template. Run Setup, open the
      **PyApp-Template (No-Terminal)** shortcut and close the example window. The first run
      may need internet access to download Python and packages.
      If you added the launcher to an existing app, keep your own code.
- [ ] **Choose the script to start.** Replace the example in `code/main.py` with your code,
      or point `main_script_path` at your existing file inside `code/`. Paths in `developer_settings.py` start
      in `code/pyapp/`, so `main_script_path = "../src/app.py"` starts `code/src/app.py`.
- [ ] **Name your app.** Set `program_name` to something recognizable, e.g. `"Kitchen Timer"`.
      Set `python_version` to a version your code and packages support.
- [ ] **List the packages you use.** PyApp runs your app in its own Python environment. A package
      installed for another project may be missing here. Use `find-imports` and review its suggestions,
      or list packages one per line inside the triple quotes in `packages`. For `import PIL` the package
      is `Pillow`. Python's own modules such as `json` need no entry.
- [ ] **Already have a dependency list?** If Setup offers to import a `requirements.txt` or
      `pyproject.toml`, review the proposed changes. If you used `pyapp-template add`, check
      `requirements_path` first. It may already point to your list. Keep each package in
      [one place](README.md#packages).
- [ ] **Run Setup with your settings**, then start your app from the shortcut with a terminal. Try one real task,
      close the app and reopen it. Check that the result or saved file is what you expected.

**If the window closes too quickly**, check the latest output in `logs/`. For a crash, open
the newest report in `crash logs/`. Find the error at the end of the traceback and look above
it for the file and line in your code. For `ModuleNotFoundError`,
check the missing name and your package list. Use `logs/` for printed output and **Project → status**
in the developer tools for Python, packages and shortcut problems.

## 2. Make it yours

- [ ] **Icon:** replace `code/pyapp/icons/icon.png`, run `code/pyapp/icons/regenerate icons.cmd`, then Setup.
- [ ] **Example settings:** put defaults into `code/pyapp/default_settings.py`. Read the editable copy with
      `import settings`. Set `user_settings_path = ""` if the app does not use a settings file.
- [ ] **README.** Replace the template instructions with what your app does, what users need,
      how to start it and one example with an expected result.
- [ ] **License:** replace the placeholder in the project's `LICENSE.md` with your chosen license.
- [ ] **AI agents:** describe your app under "This app" in `AGENTS.md`, or delete the file if you use none.
- [ ] **Leftovers:** see [what you can delete](README.md#what-you-can-delete).

## 3. Choose how it behaves

Every setting has a default that works, so change only what bothers you.

- [ ] **Main shortcut:** for an app with its own window, give the plain name to the start without a terminal:
      `no_terminal_shortcut_name = f"{program_name}"` and
      `terminal_shortcut_name = f"{program_name} (with Terminal)"`.
- [ ] **Other shortcuts:** set the names you don't want to `""`. Use `desktop_shortcuts` for the desktop.
- [ ] **Started twice.** The default `instance_policy = "allow"` lets two copies run. For an app
      that controls one device, try `"focus"` and check that a second start shows the first window.
- [ ] **When it ends.** If the terminal closes before you can read the result, try `on_success = []`
      to wait for Enter. Use `on_failure` for crashes and `on_ctrl_c` for a keyboard interrupt.
- [ ] **Clean stop:** if the app must save data or release a device, use `pyapp_api.on_stop(...)`, then try the
      STOP shortcut.
- [ ] **Saved files:** write them to `pyapp_api.data_folder()`. If users are meant to edit files that your app ships,
      list them in `keep_on_update`, or an update replaces them. Set `open_folder_path` to
      give users a shortcut to the folder, and add the folder to `.gitignore`.
- [ ] **Help:** set `help_url_or_path` to your README or manual.
- [ ] Run Setup again. `settings-diff` lists everything you changed.

## 4. Set up Git and GitHub

Keep your usual commit and push routine. PyApp can run checks locally through **Git hooks**
and on GitHub through **Actions**. You can use either or both.

- [ ] **Run Setup in each clone.** It connects the hooks to that checkout and writes the
      selected GitHub workflows to `.github/workflows/`. Rerun Setup after changing
      `git_hooks`, `github_actions` or `test_runs` in `developer_settings.py`.
- [ ] **Commit the workflow files** and include changes to `uv.lock`, `.python-version` and
      `auto_generated_icons.json` (when present) in `code/pyapp/generated/` with the changes
      that produced them. Keep `.venv/`, logs, private data and passwords out of Git.

### Choose when checks run

| When | Default for a new app |
| --- | --- |
| Before a commit | `git_hooks = ["leaks"]` checks staged changes for possible secrets and personal data. |
| Before a push | No app tests run locally by default. |
| On GitHub | `github_actions = ["leaks-main", "checks-main"]` checks for leaks, code issues and failing tests on pushes to `main` and pull requests targeting it. |

- [ ] Try [Ruff and Pyrefly](#5-check-the-code-with-ruff-and-pyrefly) and [the tests](#6-add-tests)
      by hand first. To run code checks before each commit and tests before pushing, set
      `git_hooks = ["leaks", "ruff", "pyrefly", "tests"]` and rerun Setup. For slow or
      interactive tests, choose [which tests run automatically](README.md#test-selection).
- [ ] **If a hook blocks a commit or push**, read the first failure. Commit checks see staged
      files. Push tests use the commits being sent. A fix in your working folder only helps
      once you stage it for the commit or commit it for the push.
- [ ] **Check the result on GitHub.** Open **Actions**, select the run and expand any failed
      step. If a test passes locally, check for missing files or undeclared packages.
      With the defaults, pushing a different branch alone won't trigger these checks.
      Open a pull request targeting `main` to check the changes before merging.

## 5. Check the code with Ruff and Pyrefly

These tools read your code without opening your app. You can try them before writing a single test.
PyApp downloads the tools when needed. The first run may take longer.

- [ ] Save your files. In Developer Tools, choose **App checks → check-ruff-pyrefly**.
      Press **Enter** for `project` at both the Ruff level and Pyrefly preset prompts.
      That uses the rules in [`code/pyproject.toml`](../pyproject.toml).
- [ ] Find the first reported file, line and message. Open that line in your editor and use
      the examples below to decide what to change.
- [ ] Save, rerun the check and review your changes. **App checks passed** means no blocking
      findings remain. Ruff findings and Pyrefly errors block the check. Pyrefly warnings
      appear for review and pass by default.

| What you see | What it means | What to try |
| --- | --- | --- |
| [Ruff](https://docs.astral.sh/ruff/) reports `F401` | An import is unused, such as `import math` in a file that never uses `math`. This kind of check is called linting. | Check for a missing use or remove the unnecessary import. |
| Ruff says a file would be reformatted | The layout differs from the project's formatting rules. | In VS Code use **Format Document With… → Ruff**, save and inspect the diff. Formatting alone won't fix an unused import. |
| [Pyrefly](https://pyrefly.org/) expects `float` but got `str` | A function expects a number and received text. An input box might return `"1.5"`. | Check what the function expects. Validate and convert the input before calling it. Handle empty or invalid input with a useful message. |
| Pyrefly cannot find an import | The package may be missing or the import path may be wrong. | Check the spelling and use `list-packages` to see what the app has installed. A missing type stub means type information is missing and the package itself may still work. |

For example, the function in the next section expects a number. Calling
`minutes_to_seconds("1.5")` passes text. In Python, multiplying text by 60 repeats it 60 times.
The `float` annotation helps Pyrefly spot the mistake. It does not convert the value for you.

- [ ] **Optional in VS Code.** Accept the recommended Python and Ruff extensions. Reload the
      window after the first Setup. If imports work in the app but fail in the editor, use
      **Python: Select Interpreter** and choose `code/pyapp/generated/.venv/Scripts/python.exe`.
- [ ] For separate reports run `check-ruff` or `check-pyrefly`. To change project-wide rules,
      edit `code/pyproject.toml`. Use `app_check_exclude_folders` for third-party code you
      maintain separately.

## 6. Add tests

A test calls your code with a known input and checks the result. A timer that multiplies minutes
by 6 instead of 60 can pass both code checks. A test that expects **90 seconds for 1.5 minutes**
catches that mistake.

### Write and run one test

- [ ] Open [`code/tests/test_example.py`](../tests/test_example.py) for examples. In a fresh
      template you can follow the exercise below using `unittest`, which comes with Python.
      In an existing app, try the same steps with one of your calculations or file readers.
- [ ] Create `code/timer_math.py`. Keep the calculation in a function so your window and your
      test can call the same code. Importing the module should leave the window closed.

```python
def minutes_to_seconds(minutes: float) -> float:
    return minutes * 60
```

- [ ] Create `code/tests/test_timer_math.py`. The test imports the real function, gives it
      an input and compares the answer with the result you worked out yourself.

```python
import unittest

from timer_math import minutes_to_seconds


class TimerTests(unittest.TestCase):
    def test_smoke_fractional_minutes(self) -> None:
        self.assertEqual(minutes_to_seconds(1.5), 90)
```

- [ ] Save both files. Choose **Project → run-tests** in Developer Tools and press **Enter**
      for all automatic tests. To see the test name in the output, run the following in
      PowerShell from the project folder.

```powershell
& ".\code\pyapp\Open Developer Tools Menu.cmd" run-tests --suite smoke -v
```

- [ ] Look for `test_smoke_fractional_minutes` and a passing result. If it's missing, check the
      folder and the `test_` prefix on both the file and method. `test-preview` shows the runner
      and how many tests each group contains. Zero tests proves nothing about your calculation.
- [ ] **Try a failure in the exercise.** Temporarily change `* 60` to `* 6` in `timer_math.py`,
      save and rerun. With `unittest` you should see `AssertionError: 9.0 != 90`. The first
      number is what the function returned, the second is what you expected. Restore `* 60`
      and check that the test passes again.
- [ ] Replace the exercise and example tests with checks of your own app. For each bug, try
      writing a test that reproduces it before fixing it. Keep the test so you'll know if
      the bug returns. For tests that write files, use a temporary folder as in `test_example.py`.

**What does a skipped test mean?** The runner found the test and left it out. Look for its
name and reason in the output. In the example, the app-start test is skipped on purpose
because it would open your real app. You can leave it that way. A passing run can include skips.

### Keep automatic tests unattended

- [ ] Keep camera access, windows and prompts out of module-level code. Even `test-preview`
      imports test modules. Only enable `TEST_APP_START` in `test_example.py` if starting
      the real app for a few seconds is safe on every test PC, including GitHub runners.
- [ ] **Before adding interactive tests**, choose [test selection rules](README.md#test-selection).
      With the default `test_runs = {}`, plain discovery (including `code/tests/run_all_tests.cmd`)
      can run manual tests too. For example, put this in `developer_settings.py` to run quick
      tests on development pushes and all automatic tests on `main`, tags and GitHub Actions.

```python
test_runs = {"commit": None, "push": "smoke", "push_main": "all", "github_actions": "all"}
```

- [ ] Run Setup and use **Project → test-preview** to check your selections. Choose
      **Project → run-tests** to run a group. A named group that finds no tests fails.

| Group | `unittest` method name | pytest marker |
| --- | --- | --- |
| `smoke` for quick checks | `test_smoke_…` | `@pytest.mark.smoke` |
| `standard` adds ordinary tests | `test_…` | No marker |
| `slow` for long checks | `test_slow_…` | `@pytest.mark.slow` |
| `all` includes standard and slow | No extra name needed | No extra marker needed |
| `manual` for people or devices | `test_manual_…` | `@pytest.mark.manual` |

### Optional — switch to pytest

You can keep `unittest`. Choose pytest if you prefer plain functions and `assert` statements.
It can also run your existing `unittest` classes.

- [ ] In `code/pyproject.toml`, remove the leading `# ` from the `[tool.pytest.ini_options]`
      line and **all lines in its block**. Save and run `test-preview` to confirm the runner
      changed. PyApp supplies pytest for its test runs, hooks and GitHub checks.
- [ ] For a pytest example, replace the contents of `code/tests/test_timer_math.py` with the
      following and run the same smoke command. This time the function needs no class.

```python
import pytest

from timer_math import minutes_to_seconds


@pytest.mark.smoke
def test_fractional_minutes() -> None:
    assert minutes_to_seconds(1.5) == 90
```

- [ ] Only if you need pytest installed in the app environment for direct runs or VS Code's
      **Testing** view, use `add pytest`. This also installs it for your app's users.
- [ ] When the tests get slow, try `run-tests --workers 4` with pytest. This runs tests in
      parallel. If several runs pass reliably and finish sooner, set `app_test_workers = 4`.

## 7. Before you share it

- [ ] Choose [settings for your users' PCs](README.md#settings-for-different-pcs).
      Try a fresh copy from a clone or **Code → Download ZIP** on another PC if possible.
      A copy of your working folder can hide missing files or packages.
- [ ] Follow your own README from the beginning. Run Setup, start each shortcut you kept,
      open a sample file, save the result and reopen it. Try a path with spaces. Check
      what happens when you choose **Cancel** or give the app invalid input.
- [ ] In a disposable copy with sample data, trigger a known error. Can you find the cause
      in the crash report? If you use GitHub for support, open **Report a problem** in
      the taskbar menu and review what it would send. You can cancel before submitting.
- [ ] Choose how to deliver the app. A working Python app can be shared without compiling it.

| Your users | What to do |
| --- | --- |
| Have internet | Share the repository or its ZIP. They extract the folder and run Setup. |
| Have no internet | Run `make-self-contained` in a separate copy while online. Share the whole folder and try Setup offline. |
| Want a Windows executable | Open **Build → compilation** and choose a single-file preset. Test the [build](compilation/README.md) outside your project folder. |

A compiled app includes its own launcher code. Rebuild and test it again to include a launcher update.

### Optional — sign the Windows executable

If you want Windows to show a verified publisher for your app, look into **code signing**.
A signature identifies the signer and lets Windows detect changes to the signed file.
It cannot guarantee that Windows will show no warnings. PyApp's GitHub build already
provides a separate record of which workflow built the download (an *attestation*).

- [ ] **Decide who should appear as publisher.** Check [SignPath Foundation's conditions](https://signpath.org/terms.html)
      before applying for its open-source option. The Foundation appears as publisher.
      Check bundled dependencies too, especially proprietary device libraries.
- [ ] **If you use SignPath**, follow its [GitHub guide](https://docs.signpath.io/trusted-build-systems/github).
      The template does not enable signing. A signing job uploads the unsigned build as a
      GitHub artifact, submits its ID to SignPath, waits for approval and downloads the
      signed output to a separate folder. Keep signing credentials in protected CI secrets.
- [ ] **Verify the returned file.** Replace the sample path below with your executable.
      Check that the status is `Valid` and the certificate subject matches the expected
      publisher. Stop the release if either check fails. Test the signed app too.

```powershell
$signature = Get-AuthenticodeSignature -FilePath ".\signed\My App.exe"
$signature.Status
$signature.SignerCertificate.Subject
```

Generate the attestation for the **final** download and publish that same file. Signing an already
attested executable changes its bytes. Keep any custom signing workflow separate from
the files Setup regenerates, and make sure only the signed build goes to the release.

### Optional — publish a Python package on PyPI

For people who double-click a Windows app, the ZIP or executable above is enough.
Consider [PyPI](https://pypi.org/) if other Python developers want to import part of
your code or run a command such as `uvx my-timer-cli`.

- [ ] **Choose what to package.** For example, put the timer calculation and a small command
      in a separate `cli/` project. Keep the GUI, launcher, local settings and private files
      out of the package. PyApp's `code/pyproject.toml` normally configures development tools.
- [ ] **Define the package.** Follow the [packaging tutorial](https://packaging.python.org/en/latest/tutorials/packaging-projects/).
      In `cli/pyproject.toml` choose a build backend, a unique project name, a version and
      the dependencies this package needs. For a command, add an entry like this if
      `cli/src/my_timer_cli/__init__.py` defines a function named `main`.

```toml
[project.scripts]
my-timer-cli = "my_timer_cli:main"
```

- [ ] **Test before uploading.** With [uv](https://docs.astral.sh/uv/guides/package/) installed,
      build from the project folder. Use the actual wheel filename and command name below.
      Verify the command works outside your source folder too.

```powershell
uv build --no-sources .\cli --out-dir .\dist
uvx --from .\dist\my_timer_cli-0.1.0-py3-none-any.whl my-timer-cli --help
```

- [ ] **Publish only when ready.** Inspect the wheel (`.whl`) and source archive (`.tar.gz`).
      Configure a [PyPI Trusted Publisher](https://docs.pypi.org/trusted-publishers/using-a-publisher/)
      for your own repository, workflow and environment. Have a separate, approved publish job
      upload just the tested files. Install the exact published version in a clean environment
      and repeat your example. PyApp's `release-app` handles GitHub releases only.

## 8. For each release

A **tag** such as `v1.2.0` labels a particular commit. A **GitHub release** gives people a
download page for that tag, with your notes and any extra files you attach.

- [ ] Write the changes a user will notice under `## unreleased` in the project's `CHANGELOG.md`.
      For example, “The timer now accepts half minutes.” Include any steps users need to take.
- [ ] Run `check-ruff-pyrefly`, choose **all** in `run-tests` and try the app once by hand.
      Commit the intended changes. Check `git status` for a clean working tree.
- [ ] In Developer Tools, open **GitHub → release-app**. For a first release, enter a version
      such as `1.0.0`. Later, choose what changed. For example, starting from `1.2.0`,
      a **patch** (`1.2.1`) fixes a bug, a **minor** release (`1.3.0`) adds a compatible feature
      and a **major** release (`2.0.0`) tells users to expect breaking changes.
- [ ] The tool sets `app_version`, fills in an empty `github_repository`, dates the changelog
      entry, commits the changes and creates a local tag. Check the version and repository,
      then use the push command it shows so the tag reaches GitHub too.
- [ ] Review the [release notes](DONT_CHANGE/docs/RELEASE_NOTES.md#release-of-an-app) in the
      GitHub release form. Attach any builds you want to share, publish and try the actual
      download on another PC. GitHub's **Source code (zip)** contains the tagged files.
      A locally built `.exe` needs a separate upload.

## 9. Now and then

- [ ] **Packages.** Close the app, check `list-packages --outdated` and try updating one package
      at a time with `upgrade`. Test your app before committing the new `uv.lock`.
- [ ] **Python:** `update-python` for the latest patch of a fixed series such as 3.14. A loose version
      can also move to a newer series. Use `change-python` to choose another version.
- [ ] **Launcher.** Commit your work first. Review the changes offered by `update-launcher`.
      It replaces `code/pyapp/DONT_CHANGE/`. Keep your own code and settings outside that folder.
- [ ] **Moved or renamed the folder?** Run Setup again.
