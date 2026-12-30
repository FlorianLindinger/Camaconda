# Developing Camaconda

For people who change Camaconda's code. Installation and use are described in the
[main README](../README.md), camera types in [cameras/README.md](cameras/README.md), and how to publish a new
version in the [developer checklist](pyapp/DEVELOPER_CHECKLIST.md#camaconda-release-a-new-version).

## Code layout

```
code/
  README.md            this file
  main.py              application entry point
  Make README media.cmd  makes the main README's pictures and videos (src/readme_media.py)
  cameras/             one folder per camera type (camera.py, settings.py);
                       check.py tests a camera, simulated/ provides the test beam
  src/
    config.py          developer settings (paths, colors, update rates)
    core/              state, one module per worker thread (acquisition, fit_loop,
                       metrics_loop, camera_handler), saving, utilities; the parts of
                       acquisition: control_writer (exposure, gain), background,
                       frame_timing, power_watch, overlays, live_status, saved_image,
                       message_image
    analysis/          Gaussian fit, ISO 11146 moments, processing, stability, comparison
    performance_test.py  command: what limits the frame rate on this computer
    readme_media.py    command: makes the pictures and videos of the main README
    licenses/          license texts that the packages do not include
    gui/               main window, image view, docks, power bar, test dialogs,
                       panels/ (one module per tab, and their plots),
                       window/ (the main window's parts: camera with its search and
                       installations, bars, image, captures, status; what they share is in state.py),
                       sidebar/ (one module per sidebar section)
  tests/               pytest suite and run_all_tests.cmd
  pyapp/               PyApp-Template launcher; DONT_CHANGE/ is replaced on launcher updates.
                       DONT_CHANGE/toolkit has the reusable Qt widgets, docks, threads, log messages
                       TODO.md lists open tasks
  pyapp_api.py         launcher API for installation, notifications and feedback
```

## Pictures and videos of the main README

They are on the `media` branch, not in the release ZIP. To replace them:

1. Double-click [Make README media.cmd](Make%20README%20media.cmd). In about two minutes it makes all four files with the
   simulated beam and opens their folder, `Camaconda-media` beside the repository (a Git worktree of that branch).
2. Look at each file. You can also save a file of your own there, under the same name.
3. Open a terminal in that folder and publish them:

   ```
   git add -A
   git commit -m "Update README pictures and videos"
   git push origin media
   ```

The README on GitHub shows them after a few minutes. Edit it only if a file name changes.

## Packages and launcher

The launcher is [PyApp-Template](https://github.com/FlorianLindinger/PyApp-Template)
(`code/pyapp`, described in [its README](pyapp/README.md)). The Python version and packages are
defined in [developer_settings.py](pyapp/developer_settings.py) and locked in
`code/pyapp/generated/uv.lock`. Ruff, Pyrefly and pytest are configured in
[pyproject.toml](pyproject.toml). Packages that only one camera type needs are declared in
its `camera.py`, see [cameras/README.md](cameras/README.md#python-packages-of-a-camera-type).

## Tests

Run `code/tests/run_all_tests.cmd`, or selected tests from the repository root (paths start in `code`):

```powershell
code\pyapp\DONT_CHANGE\B\run.bat dev run-tests -q tests/test_gui_bars.py -k status_bar
```

The tests use the simulated beam and need no camera. They run in 3 processes
(`app_test_workers` in [developer_settings.py](pyapp/developer_settings.py)), here and on GitHub.

## Checks

Setup enables Git hooks. Each commit runs a scan for secrets and personal data, Ruff and
Pyrefly. The `test_runs` setting in [developer_settings.py](pyapp/developer_settings.py)
selects the tests for each event.

- Pushes to `dev` and feature branches run the tests marked `@pytest.mark.smoke`. These cover
  the simulated camera, acquisition, fitting, recording, snapshots and the GUI.
- Pushes to `main` or tags run all automatic tests. Deletions and documentation-only
  pushes (`.md` and `.rst`) skip local tests.
- GitHub Actions runs all automatic tests on branch pushes and pull requests.

Use **Developer Tools → run-tests** or
`code\pyapp\DONT_CHANGE\B\run.bat dev run-tests --suite smoke` to reproduce a development
push. Use `--suite all` for the full automatic suite. A named suite must select at least one test.
