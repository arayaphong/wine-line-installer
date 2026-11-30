import hashlib
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch


PROJECT = Path(__file__).resolve().parents[2]
SPEC = importlib.util.spec_from_file_location(
    "prepare_legacy", PROJECT / "offline/phase2/prepare-legacy-microsoft.py"
)
legacy = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(legacy)


class PrepareLegacyTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.wine = self.root / "wine/bin/wine"
        self.wine.parent.mkdir(parents=True)
        self.wine.touch()
        (self.wine.parent / "wineserver").touch()
        self.workspace = self.root / "workspace"
        build = self.workspace / "build/tools/winegcc"
        build.mkdir(parents=True)
        (build / "winegcc").touch()
        self.msdelta = self.root / "msdelta.dll"
        self.msdelta.write_bytes(b"bad")
        self.destination = self.root / "output"
        inventory = {
            "windows_image": {"msdelta": {"size_bytes": 4, "sha256": hashlib.sha256(b"good").hexdigest()}},
            "dll_and_catalogs": {"microsoft_x86": []},
        }
        source = self.root / "inventory.json"
        source.write_text(json.dumps(inventory))
        inventory_patch = patch.object(legacy, "INVENTORY", source)
        inventory_patch.start()
        self.addCleanup(inventory_patch.stop)

    def test_bad_msdelta_is_rejected_before_download(self):
        with patch.object(legacy.shutil, "which", return_value="/usr/bin/tool"), \
                patch.object(legacy.subprocess, "run") as run:
            with self.assertRaisesRegex(ValueError, "pinned checksum"):
                legacy.prepare(self.wine, self.workspace, self.msdelta, self.destination)
            run.assert_not_called()
        self.assertFalse(self.destination.exists())

    def test_existing_destination_is_not_overwritten(self):
        self.destination.mkdir()
        marker = self.destination / "keep"
        marker.write_bytes(b"existing")
        with patch.object(legacy.shutil, "which", return_value="/usr/bin/tool"):
            with self.assertRaises(FileExistsError):
                legacy.prepare(self.wine, self.workspace, self.msdelta, self.destination)
        self.assertEqual(marker.read_bytes(), b"existing")

    def test_download_rejects_corrupted_package(self):
        target = self.root / "download.exe"
        entry = {"url": "https://example.invalid/package.exe", "size_bytes": 4,
                 "sha256": hashlib.sha256(b"good").hexdigest()}

        def fake_curl(command, **kwargs):
            Path(command[-1]).write_bytes(b"bad")

        with patch.object(legacy.subprocess, "run", side_effect=fake_curl):
            with self.assertRaisesRegex(ValueError, "pinned checksum"):
                legacy.download(entry, target)


if __name__ == "__main__":
    unittest.main()
