"""Slow: update-app with two real releases from GitHub, downloaded and installed in a temporary folder.

Runs only with PYAPP_SLOW_TESTS=1 (run_slow.bat sets it), because it needs internet.
"""

from __future__ import annotations

import os
import tempfile
import unittest
import zipfile
from pathlib import Path
from typing import Dict, List

import project_location  # noqa: F401 - makes the launcher importable
from pyapp.DONT_CHANGE import pyapp_settings as paths
from pyapp.DONT_CHANGE.scripts.dev_tools import update_app
from pyapp.DONT_CHANGE.scripts.errors import SetupError
from pyapp.DONT_CHANGE.scripts.github.update_check import fetch_releases
from pyapp.DONT_CHANGE.scripts.standalone import app_files

OLD, NEW = "1.1.0", "1.2.0"  # published releases of PyApp-Template, which is an app itself


@unittest.skipUnless(os.environ.get("PYAPP_SLOW_TESTS") == "1", "slow test: set PYAPP_SLOW_TESTS=1")
class RealDownloadTest(unittest.TestCase):
    def test_a_real_release_is_downloaded_installed_and_undone(self):
        folder = tempfile.TemporaryDirectory(prefix="pyapp slow ")
        self.addCleanup(folder.cleanup)
        work = Path(folder.name).resolve()
        releases, problem = fetch_releases(paths.TEMPLATE_REPOSITORY)
        self.assertEqual(problem, "")
        tags = {release["version"]: release["tag"] for release in releases}
        found: Dict[str, app_files.Release] = {}
        for version in (OLD, NEW):
            archive = work / f"{version}.zip"
            update_app._download(paths.TEMPLATE_REPOSITORY, tags[version], archive)
            found[version] = update_app._open_release(archive)
            entries = update_app._git_files(paths.TEMPLATE_REPOSITORY, tags[version])
            self.assertEqual(app_files.differing_from_git(found[version], entries or {}), [])
            settings = found[version].read("code/pyapp/DONT_CHANGE/pyapp_settings.py").decode("utf-8")
            self.assertIn(f'LAUNCHER_VERSION = "{version}"', settings)

        root = work / "app"
        with zipfile.ZipFile(work / f"{OLD}.zip") as bundle:
            bundle.extractall(work / "extracted")
        (extracted,) = (work / "extracted").iterdir()
        extracted.rename(root)
        own = root / "code" / "my data.csv"
        own.write_text("1,2", encoding="utf-8")
        plan = app_files.plan_update(root, found[OLD].files, found[NEW].files)
        self.assertEqual((plan.modified, plan.kept), ([], []))
        backup = root / "code/pyapp/generated/backups/app-1"
        app_files.apply_update(root, found[NEW], plan.steps, backup, {"from": OLD, "to": NEW})
        self.assertEqual(self.differing(root, found[NEW].files), [])
        app_files.restore(backup)
        self.assertEqual(self.differing(root, found[OLD].files), [])
        self.assertEqual(own.read_text(encoding="utf-8"), "1,2")

    def test_a_missing_release_is_a_clear_error(self):
        with tempfile.TemporaryDirectory() as folder, self.assertRaisesRegex(SetupError, "v0.0.0-missing failed"):
            update_app._download(paths.TEMPLATE_REPOSITORY, "v0.0.0-missing", Path(folder) / "x.zip")

    def differing(self, root: Path, files: Dict[str, str]) -> List[str]:
        return [name for name, digest in files.items() if app_files.file_hash(root / name) != digest]


if __name__ == "__main__":
    unittest.main()
