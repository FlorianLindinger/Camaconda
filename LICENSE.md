# Licensing

This repository may contain components governed by different licenses. The sections below define which license applies to each part of the repository.

## 1. Main project files

Except for the files described in Sections 2 and 3, all files in this repository are governed by the MIT License:

```text
MIT License

Copyright (c) 2026 Florian Lindinger

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
```

### Adapted code in the Seek Thermal backend

`code/cameras/seek_thermal_compactpro/` includes portions adapted from [libseek-thermal](https://github.com/OpenThermal/libseek-thermal). Those portions are also under the MIT License; the permission notice above applies to them together with their original copyright notice:

```text
Copyright (c) 2017 Eavise Research Group
```

### Camera manufacturer software

Camera SDKs and their Python bindings (for example FLIR's Spinnaker SDK and PySpin, or Basler's pypylon) are not part of this repository and not covered by this license. They remain under their manufacturers' license terms; users install them themselves, and packages installed into the app's environment fall under Section 3.

## 2. PyApp-Template files

The files in **`code/pyapp/DONT_CHANGE`** are provided by [PyApp-Template](https://github.com/FlorianLindinger/PyApp-Template). The backend is licensed under the MIT License; its text is in **`code/pyapp/DONT_CHANGE/LICENSE.md`**, which also names the bundled third-party files (xterm.js, MIT as well).

The other files that come with PyApp-Template, such as Setup, `developer_settings.py` and the launcher's documentation, are provided by PyApp-Template under the same MIT License.

## 3. Third-party runtimes and packages

Camaconda uses Aravis under LGPL-2.1-or-later. The Windows runtime in
[aravis-win64.zip](code/cameras/aravis/aravis-win64.zip) and its DLLs retain their own licenses.
[Aravis runtime notices](code/src/licenses/Aravis-runtime.txt) lists the licenses and corresponding
source archives. Set `CAMACONDA_ARAVIS_DIR` to load an interface-compatible replacement runtime.

The following directories, including all files and subdirectories within them, are not covered by the licenses described in Sections 1 or 2:

* **`code/pyapp/generated/.venv`** (the app's virtual environment with third-party packages)
* **`code/pyapp/generated/pythons`** (Python distributions installed by uv)
* **`code/pyapp/generated/uv`** (the uv executables)
* **`code/pyapp/generated/uv-cache`** (downloaded package files)

Any third-party packages located below a distribution's `Lib/site-packages` directory are also included in this exception because they are descendants of the relevant distribution directory.

Each Python distribution and third-party package remains governed by its own license terms. Those terms are normally included in the distribution, package, or associated metadata, such as `LICENSE`, `NOTICE`, or `.dist-info` files. Preserve those files when redistributing the corresponding components.

## 4. Git sharing and other distribution

The repository's current `.gitignore` rules exclude all directories listed in Section 3. The intended Git repository therefore contains the project source and PyApp-Template backend files, but not installed or generated Python distributions and packages.

`.gitignore` controls which files Git normally tracks; it does not change the license of any file. If you force-add an excluded file, change the ignore rules, or distribute a populated project folder by another method, you are responsible for complying with the license terms of every included Python distribution and third-party package.
