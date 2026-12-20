# Developer checklist

What to do to turn your Python code into an app other people can use. Only **1. First start** is needed
to run your code; take from the rest what your app needs. Copy the list into an issue or your notes to tick things off.

- [1. First start](#1-first-start)
- [2. Make it yours](#2-make-it-yours)
- [3. Choose how it behaves](#3-choose-how-it-behaves)
- [4. Set up Git and GitHub](#4-set-up-git-and-github)
- [5. Check the code with Ruff and Pyrefly](#5-check-the-code-with-ruff-and-pyrefly)
- [6. Add tests](#6-add-tests)
- [7. Before you share it](#7-before-you-share-it)
- [8. For each release](#8-for-each-release)
- [9. Now and then](#9-now-and-then)

**Where things are:**

- *Settings* are in [`developer_settings.py`](developer_settings.py). Each one is explained above its line.
- *Developer tools* are in [`Open Developer Tools Menu.cmd`](Open%20Developer%20Tools%20Menu.cmd). Choose one
  from the menu, or add its name in a terminal: `"Open Developer Tools Menu.cmd" status`.
- *Setup* is `Setup - run first and after folder move.cmd` in the project folder.

## 1. First start

- [ ] Put your code into the `code` folder and your main script into `code/main.py`. To keep another file name,
      set `main_script_path`.
- [ ] Set `program_name`.
- [ ] Set `python_version` to the version your code was written for.
- [ ] List your packages in `packages`. The tool `find-imports` finds them from your code. If you have a
      `requirements.txt` or `pyproject.toml`, put it into `code`, and Setup offers to take over its packages.
- [ ] Run Setup and start the app from its new shortcut.
- [ ] If something is wrong, run the tool `status`.

## 2. Make it yours

- [ ] **Icon:** replace `icons/icon.png`, run `icons/regenerate icons.cmd`, then Setup.
- [ ] **Example settings:** put options for your users into `code/settings.py`, or delete the file and set
      `user_settings_path = ""`.
- [ ] **README:** replace the text of the project's `README.md` with what your app does and how to install it.
- [ ] **License:** replace the placeholder in the project's `LICENSE.md`. Until then, nobody else may reuse your code.
- [ ] **AI agents:** describe your app under "This app" in `AGENTS.md`, or delete the file if you use none.
- [ ] **Leftovers:** see [what you can delete](README.md#what-you-can-delete).

## 3. Choose how it behaves

Every setting has a default that works, so change only what bothers you.

- [ ] **Main shortcut:** for an app with its own window, give the plain name to the start without a terminal:
      `no_terminal_shortcut_name = f"{program_name}"` and
      `terminal_shortcut_name = f"{program_name} (with Terminal)"`.
- [ ] **Other shortcuts:** set the names you don't want to `""`. Use `desktop_shortcuts` for the desktop.
- [ ] **Started twice:** `instance_policy` decides whether a second window opens.
- [ ] **When it ends or crashes:** `on_success`, `on_failure` and `on_ctrl_c`.
- [ ] **Clean stop:** if the app must save data or release a device, use `pyapp_api.on_stop(...)`, then try the
      STOP shortcut.
- [ ] **Saved files:** write them outside `code/pyapp/DONT_CHANGE`, which updates replace. Set `open_folder_path` to
      give users a shortcut to the folder, and add the folder to `.gitignore`.
- [ ] **Help:** set `help_url_or_path` to your README or manual.
- [ ] Run Setup again. `settings-diff` lists everything you changed.

## 4. Set up Git and GitHub

Skip this if you only copy the folder to others.

- [ ] Install Git if it is missing: `winget install Git.Git`
- [ ] Create the repository. With **Use this template** on GitHub you already have one; otherwise run `git init`.
- [ ] Commit the project, including `uv.lock` and `.python-version` from `code/pyapp/generated`. They make every PC
      install the same versions.
- [ ] Never commit passwords or keys. The Git hook `"leaks"` (on by default) looks for them before each commit.
- [ ] Choose what runs before a commit or push in `git_hooks`, e.g. `["leaks", "ruff", "pyrefly", "tests"]`.
- [ ] Choose what GitHub checks in `github_actions`. The default checks `main` for secrets, code problems and
      failing tests.
- [ ] Run Setup, which creates the workflow files, and commit them. Do this on every PC you develop on: the hooks are
      per PC.
- [ ] Push, then look at the **Actions** tab of the repository.
- [ ] Optional: protect `main` in the repository's **Settings → Rules**, so changes need passing checks.

## 5. Check the code with Ruff and Pyrefly

Nothing to install: the tools are downloaded when needed. [Ruff](https://docs.astral.sh/ruff/) finds mistakes and checks
the formatting, [Pyrefly](https://pyrefly.org/) finds wrong types.

- [ ] Run `check-ruff-pyrefly`.
- [ ] In VS Code, accept the recommended extensions (Python and Ruff), and reload the window once after the first Setup.
- [ ] Too strict or not strict enough? Change the rules in `code/pyproject.toml`.
- [ ] Skip code that is not yours with `app_check_exclude_folders`.

## 6. Add tests

`code/tests/test_example.py` explains how a test works. Run all tests with `code/tests/run_all_tests.cmd` or the tool
`run-tests`.

- [ ] Replace the examples with tests of your own code. Start with calculations and file reading, not with the window.
- [ ] Set `TEST_APP_START = True` in `test_example.py` if a test may start your app for a few seconds.
- [ ] Keep devices out of automatic tests: GitHub has none of your hardware.

**With unittest** (the default) there is nothing to set up. Use `unittest.TestCase` classes as in the example.

**With pytest:**

- [ ] In `code/pyproject.toml`, remove the `# ` in front of the `[tool.pytest.ini_options]` block. `run-tests`, the Git
      hooks and GitHub then use pytest and download it by themselves. The app's own packages stay unchanged.
- [ ] Put test functions into files named `code/tests/test_*.py`. The existing unittest classes keep working.
- [ ] Only if you want to run `pytest` yourself or use the **Testing** view of VS Code: add pytest to the app's
      packages with `add pytest`. Everyone who uses the app then gets it too.

**Once the tests take long:**

- [ ] Mark quick ones with `@pytest.mark.smoke`, long ones with `@pytest.mark.slow` and those that need a person or a
      device with `@pytest.mark.manual`. In unittest, name the methods `test_smoke_…`, `test_slow_…`, `test_manual_…`.
- [ ] Choose what runs when with `test_runs` ([example](README.md#test-selection)), run Setup and check the result with
      `test-preview`.
- [ ] With pytest, try `run-tests --workers 4`. If that works several times, set `app_test_workers = 4`.

## 7. Before you share it

- [ ] Choose the [settings for the PCs of your users](README.md#settings-for-different-pcs).
- [ ] Try it as a new user: copy the committed files into another folder, or better onto another PC, and run Setup there.
      `git clone` or **Code → Download ZIP** on GitHub gives you exactly these files.
- [ ] Start it once with each shortcut you kept.
- [ ] Make it crash on purpose and check that the message and the crash log would help you.
- [ ] If others report problems on GitHub, try the **Report a problem** entry in the taskbar menu.
- [ ] Pick a way to share it:

| Your users | What to do |
| --- | --- |
| Have internet | Share the repository or its ZIP. They run Setup once. |
| Have no internet | Run `make-self-contained` in a copy, share the whole folder. They run Setup once. |
| Want a single `.exe` | [Build one](compilation/README.md). It writes its own logs and crash reports; updates of the launcher are not in it. |

## 8. For each release

- [ ] Describe the changes under `## unreleased` in the project's `CHANGELOG.md`.
- [ ] Run `check-ruff-pyrefly` and `run-tests`, and try the app once by hand.
- [ ] Commit everything, then run `release-app`. It sets `app_version`, the date in the changelog and the tag.
- [ ] Push with the command it shows and publish the release on GitHub. Details:
      [Release your app](https://github.com/FlorianLindinger/PyApp-Template#release-your-app).
- [ ] Install the published ZIP once on another PC.

## 9. Now and then

- [ ] **Packages:** `list-packages --outdated`, then `upgrade`, test, and commit `uv.lock`.
- [ ] **Python:** `update-python` for bug fixes, `change-python` for a new version.
- [ ] **Launcher:** `update-launcher`. Your code and settings stay.
- [ ] **Moved or renamed the folder?** Run Setup again.
