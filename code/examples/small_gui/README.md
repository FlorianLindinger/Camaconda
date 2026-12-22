# Small GUI example

A starting point for your own PySide6 app. It has a settings sidebar with search, settings
that are kept after closing, one background worker and a test that starts the app.

From the repository root, in PowerShell:

```powershell
cd code
.\pyapp\generated\.venv\Scripts\python.exe -m examples.small_gui.main
```

## Make it your app

1. Create a repository from [PyApp-Template](https://github.com/FlorianLindinger/PyApp-Template).
   Add `PySide6` and `numpy` to `packages` in its `code/pyapp/developer_settings.py`.
2. Copy these from Camaconda, keeping their folders:
   - `code/src/gui/widgets/`
   - `code/src/core/log.py` and `code/src/core/utils.py`
3. Copy `main.py` from here to `code/main.py`, and `code/tests/test_small_gui.py` to
   `code/tests/`. In the test, change `from examples.small_gui.main import` to
   `from main import` and `from examples.small_gui import main` to `import main`. Copy
   Camaconda's `code/pyproject.toml` too if you have none: it tells pytest where `code` is.
4. In `code/main.py`, pass `pyapp_api.open_user_state` to `MainWindow` (after
   `import pyapp_api`). Set `user_state_id` in `developer_settings.py`; the launcher then
   keeps the settings through updates.
5. Replace `Worker.step` and the widgets. Camaconda's [license](../../../LICENSE.md) applies
   to the copied files.

## How it fits together

| Part | What to know |
|---|---|
| `Settings` | The sidebar replaces it as a whole, the worker reads it. |
| `Worker.step` | Runs in its own thread. It returns a result and never touches a widget. |
| `show_reading` | Receives each result in the GUI thread. |
| `setObjectName` | Only widgets with a name are saved. Renaming one forgets its value. |
| `log` | Messages appear in the console and below the sidebar. |

The other widgets are in [`src/gui/widgets`](../../src/gui/widgets). Camaconda's main window
shows them in use. For a live image, start from `ImageWindow` in `image_window.py`.
