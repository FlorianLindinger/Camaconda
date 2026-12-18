"""Select the suite in the worker processes of parallel tests (see suite_runner.py).

The only file in this folder, because the folder goes on the import path of the app's tests.
"""

from __future__ import annotations

import os
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path

_spec = spec_from_file_location("_pyapp_suite_runner", Path(__file__).parents[1] / "suite_runner.py")
if _spec is None or _spec.loader is None:
    raise ImportError("suite_runner.py not found")
_suite_runner = module_from_spec(_spec)
_spec.loader.exec_module(_suite_runner)

_plugin = _suite_runner.SuitePlugin(os.environ.get(_suite_runner.SUITE_VARIABLE, _suite_runner.DISCOVERY))
pytest_configure = _plugin.pytest_configure
pytest_collection_modifyitems = _plugin.pytest_collection_modifyitems
