# Third-party notices

The license of this project is in [LICENSE](LICENSE). It covers all files except those described here,
which have other authors or licenses.

## 1. Code and files from others

<!-- List what you took from others: copied code, icons, fonts, data or a manufacturer's DLL. Example:

### Fit function in code/fitting.py

Adapted from [project name](https://github.com/owner/project), MIT License,
Copyright (c) 2024 Name of the author.

Paste the license text too when that license asks for it. Installed Python packages are not listed here:
see Section 3. -->

## 2. PyApp-Template files

The files in **`code/pyapp/DONT_CHANGE`** are provided by [PyApp-Template](https://github.com/FlorianLindinger/PyApp-Template). The backend is licensed under the MIT License; its text is in **`code/pyapp/DONT_CHANGE/LICENSE.md`**, which also names the bundled third-party files (xterm.js, MIT as well).

The other files that come with PyApp-Template, such as Setup, `developer_settings.py`, the icons, the example app and the documentation, are provided by PyApp-Template under the same MIT License. A placeholder in `LICENSE` does not restrict their use. `LICENSE` is for the project's own code and changes.

## 3. Python distributions and third-party packages

The following directories, including all files and subdirectories within them, are not covered by `LICENSE` or by Sections 1 and 2:

* **`code/pyapp/generated/.venv`** (the app's virtual environment with third-party packages)
* **`code/pyapp/generated/pythons`** (Python distributions installed by uv)
* **`code/pyapp/generated/uv`** (the uv executables)
* **`code/pyapp/generated/uv-cache`** (downloaded package files)

Any third-party packages located below a distribution's `Lib/site-packages` directory are also included in this exception because they are descendants of the relevant distribution directory.

Each Python distribution and third-party package remains governed by its own license terms. Those terms are normally included in the distribution, package, or associated metadata, such as `LICENSE`, `NOTICE`, or `.dist-info` files. Preserve those files when redistributing the corresponding components.

## 4. Git sharing and other distribution

The repository's current `.gitignore` rules exclude all directories listed in Section 3. The intended Git repository therefore contains the project source and PyApp-Template backend files, but not installed or generated Python distributions and packages.

`.gitignore` controls which files Git normally tracks; it does not change the license of any file. If you force-add an excluded file, change the ignore rules, or distribute a populated project folder by another method, you are responsible for complying with the license terms of every included Python distribution and third-party package.
