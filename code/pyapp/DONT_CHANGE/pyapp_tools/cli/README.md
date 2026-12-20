# pyapp-template

Turns a Python script or GUI into a Windows app that others can start with a double-click. This command
downloads the newest release of [PyApp-Template](https://github.com/FlorianLindinger/PyApp-Template) and sets
it up. It needs Windows and [uv](https://docs.astral.sh/uv/).

It is not on PyPI yet, so `uvx` takes it from GitHub, which also needs Git. Replace `pyapp-template` below with:

```
uvx --from "git+https://github.com/FlorianLindinger/PyApp-Template#subdirectory=code/pyapp/DONT_CHANGE/pyapp_tools/cli" pyapp-template
```

## A new app

```
pyapp-template new "My App"
```

Creates the folder `My App` with an example app named "My App" and runs Setup. Put your code in
`code/main.py`, then start the app with its shortcut.

Choose the Python version and the packages right away, so that Setup installs the right ones:

```
pyapp-template new "My App" --python 3.13 --packages pandas PySide6
```

Both can be changed later in `code/pyapp/developer_settings.py`, like everything else.

## An existing project

```
cd my-project
pyapp-template add
```

Adds the launcher to the project in the current folder and runs Setup. Your files are never changed or
replaced. Your Python files must be in a folder named `code`.

It uses the packages of your `pyproject.toml` (`[project]` `dependencies`) or else your `requirements.txt`, from the
project folder or `code`. Keep changing them in that file. If a file has something the launcher cannot read
directly, such as `-r other.txt` or uv's `[tool.uv.sources]`, Setup asks what to do with its packages.

| Option | What it does |
| --- | --- |
| `--main code/app.py` | `add`: the file that starts the app. Needed if `code` has several Python files and no `main.py`. |
| `--name "My App"` | `add`: the app's name. Default: the name of the project folder. |
| `--python 3.13` | The app's Python version, 3.8 or newer. Default: the one of the template. |
| `--packages pandas "numpy>=2"` | Packages to install. Put a package with a version limit in quotes. |
| `--no-setup` | Only creates the files. Run the Setup file in the project folder later. |
| `--zip PATH` | Uses a `PyApp-Template-<version>.zip` you downloaded instead of the newest release. |

Later launcher updates come from the app's own developer tool `update-launcher`.
