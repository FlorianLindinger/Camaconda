# pyapp-template

Turns a Python script or GUI into a Windows app that others can start with a double-click. This command
downloads the newest release of [PyApp-Template](https://github.com/FlorianLindinger/PyApp-Template).
It needs [uv](https://docs.astral.sh/uv/). Run Setup on Windows when you're ready.

`uvx pyapp-template` shows both commands, `uvx pyapp-template --version` the version. uv can reuse an
older copy it has stored: `uvx pyapp-template@latest` gets the newest one.
It has the same version as the PyApp-Template release it was published with, but always downloads the newest release.

To run the CLI from the GitHub repository, install Git and replace `pyapp-template` below with:

```
uvx --from "git+https://github.com/FlorianLindinger/PyApp-Template#subdirectory=code/pyapp/DONT_CHANGE/pyapp_tools/cli" pyapp-template
```

## A new app

```
uvx pyapp-template new "My App"
```

Creates the folder `My App` with an example app named "My App". With just `uvx pyapp-template new`,
the folder and app are both named `App built with PyApp-Template`. Run the generated Setup file
before starting the app from its shortcut. Put your code in `code/main.py`.

You can choose the Python version and packages before running Setup.

```
uvx pyapp-template new "My App" --python 3.13 --packages pandas PySide6
```

Both can be changed later in `code/pyapp/developer_settings.py`, like everything else.

## An existing project

```
cd my-project
uvx pyapp-template add
```

Adds the launcher to the project in the current folder. Run the generated Setup file when ready.
Your existing files are preserved.

The launcher needs your app in a folder named `code`. If the project has none, `add` lists the files it would
move there and asks first. The README, license, package lists, `docs`, virtual environments and names starting
with `.` stay where they are. It doesn't offer this for projects built as a package.

It uses the packages of your `pyproject.toml` (`[project]` `dependencies`) or else your `requirements.txt`, from the
project folder or `code`. Keep changing them in that file. If a file has something the launcher cannot read
directly, such as `-r other.txt` or uv's `[tool.uv.sources]`, Setup asks what to do with its packages.

| Option | What it does |
| --- | --- |
| `--main code/app.py` | `add`: the file that starts the app. Needed if there are several Python files and no `main.py`. |
| `--name "My App"` | `add`: the app's name. Default: the name of the project folder. |
| `--python 3.13` | The app's Python version, 3.8 or newer. Default: the one of the template. |
| `--packages pandas "numpy>=2"` | Packages to install. Put a package with a version limit in quotes. |
| `--setup` | Run Setup immediately after creating the files (Windows only). |
| `--zip PATH` | Uses a `PyApp-Template-<version>.zip` you downloaded instead of the newest release. |

Later launcher updates come from the app's own developer tool `update-launcher`.
