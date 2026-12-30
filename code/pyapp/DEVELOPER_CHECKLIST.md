# Developer checklist

Start with [First start](#1-first-start). Copy the checklist into your notes and tick off what you need.

For a first small change, run the app, change one thing and try it again.
Then [check the code](#5-check-the-code-with-ruff-and-pyrefly),
[write one test](#6-add-tests) and commit your work. You can add automatic checks later.

- [1. First start](#1-first-start)
- [2. Make it yours](#2-make-it-yours)
- [3. Choose how it behaves](#3-choose-how-it-behaves)
- [4. Set up Git and GitHub](#4-set-up-git-and-github)
  - [Secure the repository on GitHub](#secure-the-repository-on-github)
- [5. Check the code with Ruff and Pyrefly](#5-check-the-code-with-ruff-and-pyrefly)
- [6. Add tests](#6-add-tests)
- [7. Before you share it](#7-before-you-share-it)
  - [Windows code signing](#optional--sign-the-windows-executable)
  - [A DOI with Zenodo](#optional--make-your-app-citable-with-a-doi)
  - [Publishing to PyPI](#optional--publish-a-python-package-on-pypi)
- [8. For each release](#8-for-each-release)
  - [Camaconda: release a new version](#camaconda-release-a-new-version)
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
- [ ] **License:** replace everything in the project's `LICENSE` with the text of your chosen license, and
      add nothing else: GitHub then recognizes it.
- [ ] **Code and files from others:** list them in `THIRD_PARTY_NOTICES.md`, for example copied code, icons
      or a manufacturer's DLL.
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

### Secure the repository on GitHub

GitHub copies the template's files into your repository, but not its settings. Turn these on once
for each repository, in this order. It takes about 10 minutes. The most useful ones come first.

Everything here is free for a public repository. In a private one, GitHub offers secret scanning,
CodeQL and rulesets only with some paid plans, so skip what you don't see.

**1. Protect your account.** Whoever gets into your account can change your app for all its users.

- [ ] Click your picture → **Settings → Password and authentication**. Turn on two-factor
      authentication or add a passkey. Save the recovery codes somewhere other than this PC.

**2. Let GitHub watch for problems.** In the repository, open **Settings → Advanced Security** and
enable:

| Setting | What it does | What you do later |
| --- | --- | --- |
| **Private vulnerability reporting** | People can tell you about a security problem without making it public. | Answer reports under the **Security** tab. |
| **Dependabot alerts** | Warns you when a package in `uv.lock` has a known vulnerability. | Check whether your app uses the affected part. Update the package or dismiss the alert with a reason. |
| **Dependabot security updates** | Opens a pull request when a fixed version exists. | Test your app with it before merging. You can also close it and run `upgrade` in Developer Tools. |
| **Secret Protection** and its **Push protection** | Finds passwords and keys in the repository and stops a push that contains one. | If a secret was pushed, replace it where you got it. Deleting the file is not enough, because the history keeps it. |

- [ ] All four are enabled. Leave **Dependabot version updates** off: it opens a pull request for
      every new version, and PyApp's own actions are updated with the launcher. To hear about new
      versions, add `"updates-monthly"` to `github_actions` instead: one issue lists them all.
- [ ] **Optional:** add `.github/SECURITY.md` with the versions you still fix and how soon you usually
      answer. Private reporting works without it.

**3. Scan your code.** CodeQL looks for mistakes that attackers can use, for example a file name
from the internet that is opened unchecked. It needs no file in your repository.

- [ ] On the same page, next to **CodeQL analysis**, choose **Set up → Default → Edit**. Keep
      **Python** and **GitHub Actions**. Leave out JavaScript unless you wrote some: the template
      only brings a finished library. Then choose **Enable CodeQL**.
- [ ] After a few minutes, open **Security → Code scanning** and read each alert. Fix those in your
      own code. Report real ones in `code/pyapp/DONT_CHANGE/` to
      [PyApp-Template](https://github.com/FlorianLindinger/PyApp-Template/security/advisories/new)
      instead of editing them, since updates replace that folder. An alert can be a false alarm:
      dismiss it and write down why.

**4. Limit what workflows may do.** Open **Settings → Actions → General**.

- [ ] Under **Workflow permissions**, choose read access only. PyApp's workflows ask for more
      where they need it.
- [ ] Under approval for pull requests from forks, choose **Require approval for all external
      contributors**. Nobody else's code then runs in your Actions before you have looked at it.
- [ ] Turn on the option that actions must be pinned to a **full-length commit SHA**. A changed or
      hijacked action then can't slip in. PyApp's workflows already do this. If one of your own
      stops working, pin its actions the same way.

**5. Protect `main` and your version tags.** Open **Settings → Rules → Rulesets**. Do this after the
checks have run once, because GitHub only suggests checks it has seen.

- [ ] **New ruleset → New branch ruleset.** Set it to **Active** and add the default branch as target.
      Turn on **Restrict deletions**, **Block force pushes** and **Require status checks to pass**.
      Add the checks `leaks` and `PyApp app checks`. Changes that fail them can't reach `main`.
      New commits then get there through a pull request from another branch.
- [ ] **New ruleset → New tag ruleset.** Set it to **Active** and add the pattern `v*` as target.
      Turn on **Restrict deletions**, **Restrict updates** and **Block force pushes**. A version then
      always means the same code. A wrong tag needs a new version number.

**6. Decide whether releases can be changed.** Immutable releases lock the files and the tag once a
release is published, so nobody can swap your `.exe` later. You can still edit the text.

- [ ] Open **Settings → General → Releases** and choose **Enable release immutability**. From then on,
      attach all files to a **draft** release and publish it last.
- [ ] **If GitHub builds your `.exe`** (`compile-main` or `compile-all` in `github_actions`), you
      don't need to do anything: the build creates a draft, adds its files and then publishes it. To check
      the files first, save a draft release for the tag *before* you push the tag. The build adds its files
      to that draft, and you publish it.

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
- [ ] If people also use your app in their own, older Python, try `run-tests --python 3.10` and set
      `test_python_versions = ["3.10"]`. The GitHub checks then test both versions.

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
- [ ] **If you share an `.exe`:** it also contains software by others, so say in the README and in the release notes
      that your license covers only your own code. Read the license messages of `compile-app` too. For example:

      > My App's own code is under the MIT License. The `.exe` also contains Python and other packages, for example
      > PySide6 (LGPL), under their own licenses. To read them, right-click the app's taskbar button and choose the
      > last entry.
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
It does not remove the Windows warning at once: Windows also warns about new signed files until enough
people have used them. With the same signer, that trust carries over to your next versions.
PyApp's GitHub build already provides a separate record of which workflow built the download
(an *attestation*).

| Way | Cost | Shown as publisher | Who can use it |
| --- | --- | --- | --- |
| [SignPath Foundation](https://signpath.org) | Free | SignPath Foundation | Open-source projects that meet [its conditions](https://signpath.org/terms.html) |
| [Microsoft Artifact Signing](https://learn.microsoft.com/en-us/azure/artifact-signing/quickstart) | Monthly fee | You | Individuals and organizations in [some countries](https://learn.microsoft.com/en-us/azure/artifact-signing/quickstart#prerequisites) |
| Certificate from a certificate authority | Yearly fee | You | Anyone who passes the identity check |

The steps below are for SignPath. The template can't do them for you, because the account and the
approval of each release are yours.

**1. Check that your app qualifies.**

- [ ] The whole app has an [OSI-approved license](https://opensource.org/licenses), such as MIT, and
      contains no proprietary parts. Look at bundled files too, for example a manufacturer's DLL.
- [ ] Your license is easy to find. If GitHub doesn't show its name on the repository page, put the
      license text alone in `LICENSE` and other notices in `THIRD_PARTY_NOTICES.md`.
- [ ] You have already published a release with the unsigned `.exe`. SignPath requires this.
- [ ] Everyone in the project uses two-factor authentication on GitHub.

**2. Add a code signing policy.**

- [ ] Put this into your README and link to it from your release texts. Delete the
      privacy points that don't apply, and add everything else your app sends or connects to.

```markdown
## Code signing policy

Free code signing provided by [SignPath.io](https://signpath.io), certificate by
[SignPath Foundation](https://signpath.org).

- Committers and reviewers: [your name](https://github.com/your-account)
- Approvers: [your name](https://github.com/your-account)

### Privacy

This program does not collect or send usage data. It connects to other systems only for:

- **Update check:** at most once a day, it asks GitHub for the newest release. The request contains no
  data about you, but GitHub sees your IP address. Updates are installed only when you agree.
- **Installation:** Setup downloads Python and packages from GitHub and the Python Package Index (PyPI).
- **Problem reports:** a report opens in your browser as a GitHub form. Nothing is sent until you submit it.

The privacy policies of
[GitHub](https://docs.github.com/en/site-policy/privacy-policies/github-general-privacy-statement) and
[PyPI](https://policies.python.org/pypi.org/Privacy-Notice/) apply to their services.
```

The update check only runs with `check_for_app_updates = True`. If your app connects to nothing on its
own, use SignPath's sentence instead: "This program will not transfer any information to other networked
systems unless specifically requested by the user or the person installing or operating it."

**3. Apply and set up SignPath.**

- [ ] [Apply](https://signpath.org/apply.html) with the link to your repository. Wait for the answer
      before you continue.
- [ ] In SignPath, follow its [GitHub guide](https://docs.signpath.io/trusted-build-systems/github): add
      **GitHub.com** as trusted build system, link it to your project and install the SignPath GitHub App.
- [ ] Create an API token in SignPath. On GitHub, save it under **Settings → Secrets and variables →
      Actions** as `SIGNPATH_API_TOKEN`. Never put it into a file.

**4. Add signing to the build.**

- [ ] Rename `.github/workflows/pyapp-app-compile.yml`, for example to `signed-build.yml`, and remove
      the `compile` choice from `github_actions`. Setup then leaves your version alone. Compare it with
      the template's workflow after launcher updates.
- [ ] In the job `compile`, give the `upload-artifact` step `id: unsigned`, and add
      `unsigned: ${{ steps.unsigned.outputs.artifact-id }}` to the job's `outputs`.
- [ ] In the job `publish`, add these steps after the download, **before** the attestation: signing
      changes the file, so a proof made earlier would not match.

```yaml
      - name: Sign with SignPath
        if: startsWith(github.ref, 'refs/tags/')
        uses: signpath/github-action-submit-signing-request@<full commit SHA of its latest release>
        with:
          api-token: ${{ secrets.SIGNPATH_API_TOKEN }}
          organization-id: <from SignPath>
          project-slug: <from SignPath>
          signing-policy-slug: <from SignPath>
          github-artifact-id: ${{ needs.compile.outputs.unsigned }}
          output-artifact-directory: signed
          wait-for-completion-timeout-in-seconds: 7200  # you approve by hand meanwhile
      - name: Use the signed files
        if: startsWith(github.ref, 'refs/tags/')
        shell: pwsh
        run: Copy-Item signed/*.exe dist/ -Force
```

- [ ] Allow at least the same extra time in `timeout-minutes` of the job `publish`.

**5. For each release.**

- [ ] Save a draft release for the tag, so that nothing is published before you have checked it.
- [ ] Push the tag and wait for SignPath's request. Check the version and commit, then approve it.
- [ ] Verify the file from the release. Replace the sample path below with your executable. The status
      must be `Valid` and the subject must name the expected publisher. If not, don't publish it.
- [ ] Start the signed app once and try its main function.

```powershell
$signature = Get-AuthenticodeSignature -FilePath ".\signed\My App.exe"
$signature.Status
$signature.SignerCertificate.Subject
```

### Optional — make your app citable with a DOI

Useful if people use your app for research. A **DOI** is a permanent link to one exact version that
papers can cite. [Zenodo](https://zenodo.org) creates it for free and keeps a copy of your code. An
**ORCID** is a permanent ID for you as an author, so the citation is linked to the right person.

Zenodo only archives releases that you publish **after** step 3, and only from public repositories.
An archived version can't simply be deleted, so check that the repository contains nothing private.

- [ ] **1. Get an ORCID.** Register at [orcid.org](https://orcid.org/register) and copy your ID.
- [ ] **2. Describe your app.** Create `CITATION.cff` in the project folder. GitHub then shows
      **Cite this repository**, and Zenodo takes the title and authors from it. Leave out `orcid` if you
      have none.

```yaml
cff-version: 1.2.0
message: "If you use this app in research, please cite the version you used."
type: software
title: "My App"
authors:
  - given-names: Your first name
    family-names: Your last name
    orcid: "https://orcid.org/0000-0000-0000-0000"
version: "1.2.0"
date-released: "2026-01-31"
license: MIT
repository-code: "https://github.com/your-account/your-repository"
```

- [ ] **3. Connect Zenodo.** Log in to [zenodo.org](https://zenodo.org) with GitHub, open
      [its GitHub page](https://zenodo.org/account/settings/github/) and switch your repository **On**.
- [ ] **4. Publish a release** on GitHub. A draft or a tag alone is not enough. Zenodo's GitHub page shows
      the DOI after a few minutes. Check the title and authors there.
- [ ] **5. Show the DOI.** Zenodo gives one DOI for each version and one for all versions. Put the one
      for all versions into your README and into `CITATION.cff` as `doi: 10.5281/zenodo.1234567`.
- [ ] **For each later release**, `release-app` sets `version` and `date-released` in `CITATION.cff`.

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
- [ ] After adding, removing or updating packages, check that your license texts are still right: the license part of
      `README.md`, `THIRD_PARTY_NOTICES.md` if you have one, and what `compile-app` says about licenses.
- [ ] In Developer Tools, open **GitHub → release-app**. For a first release, enter a version
      such as `1.0.0`. Later, choose what changed. For example, starting from `1.2.0`,
      a **patch** (`1.2.1`) fixes a bug, a **minor** release (`1.3.0`) adds a compatible feature
      and a **major** release (`2.0.0`) tells users to expect breaking changes.
- [ ] The tool lists packages with newer versions. To update them first, cancel, run `upgrade`,
      test the app and commit `uv.lock`. Otherwise continue with the recorded versions.
- [ ] The tool sets `app_version`, fills in an empty `github_repository`, dates the changelog
      entry, updates the version and date in `CITATION.cff` if you have one, commits the changes and creates a local tag. Check the version and repository,
      then use the push command it shows so the tag reaches GitHub too.
- [ ] Review the [release notes](DONT_CHANGE/docs/RELEASE_NOTES.md#release-of-an-app) in the
      GitHub release form. Attach any builds you want to share, publish and try the actual
      download on another PC. GitHub's **Source code (zip)** contains the tagged files.
      A locally built `.exe` needs a separate upload.

### Camaconda: release a new version

Camaconda's own steps, in order. Example version: `1.5.0`.

**Test the `.exe` first, tag afterwards.** The tag must be on the commit that the tested `.exe` was built from.

#### 1. Prepare on `dev`

- [ ] `CHANGELOG.md`: everything a user will notice is under `## unreleased`.
- [ ] Set the version and today's date in three places:

  | File | Change |
  | --- | --- |
  | `code/pyapp/developer_settings.py` | `app_version = "1.5.0"` |
  | `CITATION.cff` | `version` and `date-released` |
  | `CHANGELOG.md` | `## unreleased` becomes `## 1.5.0 - <date>` |

- [ ] If the interface changed: double-click `code/readme_media/Make README media.cmd`, look at the files and push the `media` branch.
- [ ] If packages changed: the license part of `README.md`, `THIRD_PARTY_NOTICES.md` and **Advanced → Licenses…**
      name all of them.
- [ ] Commit and push. Wait until the GitHub checks are green.

#### 2. Merge and build

- [ ] On GitHub, open a pull request from `dev` to `main`. Merge it with **Create a merge commit** when its checks are green.
- [ ] [Actions → Compile app](https://github.com/FlorianLindinger/Camaconda/actions/workflows/camaconda-windows-build.yml)
      → **Run workflow** on `main`.
- [ ] Download `windows-build` from the finished run and unpack it.

#### 3. Test the `.exe` with a real camera

- [ ] Live image, fit, 3D view, snapshot and recording.
- [ ] Unplug the camera and plug it in again.
- [ ] Update an installed older version: layout, camera settings and calibration stay.

Something is wrong? Fix it on `dev` and start again at step 1. Nothing is public yet.

#### 4. Tag

- [ ] If the release is on a later day than the date from step 1, correct the date and repeat step 2.
- [ ] In PowerShell, in the project folder:

  ```powershell
  git switch main
  git pull
  ```

- [ ] Open [`Open Developer Tools Menu.cmd`](Open%20Developer%20Tools%20Menu.cmd), choose `release-app` and enter `1.5.0`.
      It creates the tag `v1.5.0`. Run the push command it shows.

#### 5. Publish

- [ ] Rename the tested file to `Camaconda-1.5.0-windows.exe`. Make the ZIP and the checksums:

  ```powershell
  git archive --format=zip --prefix=Camaconda/ -o ..\Camaconda-1.5.0.zip v1.5.0
  Get-FileHash ..\Camaconda-1.5.0.zip, <path of the .exe>
  ```

- [ ] Write both checksums into `SHA256SUMS.txt`, one line per file: `<checksum> *<file name>`.
- [ ] Write the release text into `release-notes.md`. Use the text of the
      [last release](https://github.com/FlorianLindinger/Camaconda/releases/latest) as a pattern: **Which download?**
      comes first and recommends the ZIP. The `.exe` is the backup.
- [ ] Make a draft with labels, which GitHub shows instead of the file names (only possible with this command, in Git Bash
      in the folder with the files). Look at the draft on GitHub, then publish it there:

  ```bash
  gh release create v1.5.0 --draft --verify-tag --title "Camaconda 1.5.0" --notes-file release-notes.md \
    "Camaconda-1.5.0.zip#Recommended: Camaconda folder (extract, then run Setup)" \
    "Camaconda-1.5.0-windows.exe#Backup: single .exe without Setup" \
    "SHA256SUMS.txt#Checksums of both files"
  ```

- [ ] Open the release page, download the ZIP and run its Setup once, best on another PC.
- [ ] Look at the README on GitHub: the pictures load.
- [ ] `git switch dev`

#### If something goes wrong

- **A check is red on GitHub:** open it, read the first error, fix it on `dev` and push again.
- **The version, date or text is wrong, and the tag is not pushed yet:** delete the tag with `git tag -d v1.5.0`,
  correct it on `dev` and continue at step 2.
- **The release is already public:** leave its tag and files as they are, because people may have downloaded them.
  Fix the problem and publish the next patch version, such as `1.5.1`.

## 9. Now and then

- [ ] **Packages.** Close the app, check `list-packages --outdated` and try updating one package
      at a time with `upgrade`. Test your app before committing the new `uv.lock`.
      `"updates-monthly"` in `github_actions` reminds you with a GitHub issue.
- [ ] **Security.** Open the **Security** tab on GitHub and go through new alerts.
- [ ] **Python:** `update-python` for the latest patch of a fixed series such as 3.14. A loose version
      can also move to a newer series. Use `change-python` to choose another version.
- [ ] **Launcher.** Commit your work first. Review the changes offered by `update-launcher`.
      It replaces `code/pyapp/DONT_CHANGE/`. Keep your own code and settings outside that folder.
- [ ] **Moved or renamed the folder?** Run Setup again.
