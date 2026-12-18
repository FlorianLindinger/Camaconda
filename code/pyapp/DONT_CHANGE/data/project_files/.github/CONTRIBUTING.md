# Contributing to PyApp-Template

Thanks for helping. For a bug or an idea, open an issue first, so nobody works on it twice.

The launcher is in `code/pyapp/DONT_CHANGE`. Its [AGENTS.md](../code/pyapp/DONT_CHANGE/AGENTS.md) explains
how to add settings, shortcuts and icons, and its [README](../code/pyapp/DONT_CHANGE/README.md) what each file does.

## Set up

1. Clone the repository on Windows and run `Setup - run first and after moving folder.cmd`.
2. Run `code\pyapp\DONT_CHANGE\pyapp_tools\maintain\enable_git_hooks.bat`, so the checks run before
   you commit and push.

## Rules

- **Python 3.8 and the standard library only** in `DONT_CHANGE`: the launcher runs before any package
  is installed.
- **Changelog:** describe every launcher change in `code/pyapp/DONT_CHANGE/CHANGELOG.md`, for the people
  who update their apps.
- **Copied files:** after changing a file outside `DONT_CHANGE`, run
  `pyapp_tools\maintain\update_project_files.bat` and commit the copy too.
- **Bug fixes** come with a test that fails without the fix.

## Check your change

Run these in `code\pyapp\DONT_CHANGE\pyapp_tools`:

| Command | What it does |
| --- | --- |
| `checks\check_quick.bat` | Ruff, Pyrefly and all regular tests (1 to 2 minutes) |
| `checks\single\verify_launcher.bat --fix` | Only Ruff and Pyrefly, and fixes what Ruff can |
| `tests\run_all.bat test_settings.py` | Only the named test files |

Open the pull request against `main`. GitHub then runs the tests again on Python 3.8 and the newest
Python, and a first Setup on a clean Windows.

<!-- Only for the template: Setup removes this file from apps made with it. -->
