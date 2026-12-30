# Third-party notices

Camaconda is released under the MIT License in [LICENSE](LICENSE). It covers all files in this repository
except the adapted code named in Section 1 and those described in Sections 2 and 3. This file names the parts that have other authors or licenses.

## 1. Main project files

### Adapted code in the Seek Thermal backend

`code/cameras/seek_thermal_compactpro/` includes portions adapted from [libseek-thermal](https://github.com/OpenThermal/libseek-thermal). Those portions are also under the MIT License; the permission notice in [LICENSE](LICENSE) applies to them together with their original copyright notice:

```text
Copyright (c) 2017 Eavise Research Group
```

### Adapted code in the beam fit

`code/src/analysis/least_squares.py` is a shortened version of `scipy.optimize.least_squares` from [SciPy](https://github.com/scipy/scipy). It stays under SciPy's BSD-3-Clause license; its text is in [SciPy.txt](code/src/licenses/SciPy.txt).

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

## 5. The `.exe`

The single `.exe` contains Camaconda's own code under the MIT License, the parts named in Sections 1 and 2, and the
Python runtime and packages described in Section 3. Each part keeps its own license, so the `.exe` as a whole is not
only under the MIT License.

You may use the `.exe` for free, also commercially, and share it. If you share it, follow the licenses of all parts:

* Keep the license texts. The `.exe` includes them: **Advanced → Licenses…**.
* Qt and PySide6 (LGPL-3.0), FFmpeg inside OpenCV and Aravis (both LGPL-2.1-or-later) also require that people can get the source
  code of these libraries and use the `.exe` with their own version of them. **Advanced → Licenses…** and Section 3 say how.

The same applies to a project folder after Setup, which contains Python and the packages.
