import hashlib
import importlib.util
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch


PROJECT = Path(__file__).resolve().parents[2]
SPEC = importlib.util.spec_from_file_location("prepare_packages", PROJECT / "offline/phase2/prepare-packages.py")
packages = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(packages)


class PreparePackagesTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.source = self.root / "source"
        self.destination = self.root / "destination"
        self.files = {
            "runtime-debs/runtime.deb": b"runtime",
            "media-parser-debs/parser.deb": b"parser",
        }
        source_rows = []
        for name, data in self.files.items():
            path = Path(name)
            (self.source / path.parent).mkdir(parents=True, exist_ok=True)
            (self.source / path.parent / "SHA256SUMS").write_text(
                f"{hashlib.sha256(data).hexdigest()}  {path.name}\n"
            )
            source_rows.append(f"{hashlib.sha1(data).hexdigest()}  {name}\n")
        (self.source / "debian-snapshot-sha1s.txt").write_text("".join(source_rows))
        phase = patch.object(packages, "PHASE", self.source)
        phase.start()
        self.addCleanup(phase.stop)

    def run_prepare(self, corrupt_download=False):
        def fake_curl(command, check):
            self.assertTrue(check)
            sha = command[-3].rsplit("/", 1)[-1]
            data = next(data for data in self.files.values() if hashlib.sha1(data).hexdigest() == sha)
            Path(command[-1]).write_bytes(b"bad" if corrupt_download else data)

        with patch.object(packages.shutil, "which", return_value="/usr/bin/curl"), \
                patch.object(packages.subprocess, "run", side_effect=fake_curl) as run:
            packages.prepare(self.destination)
            return run.call_count

    def test_downloads_and_reuses_verified_packages(self):
        self.assertEqual(self.run_prepare(), 2)
        self.assertEqual(self.run_prepare(), 0)
        for name, data in self.files.items():
            self.assertEqual((self.destination / name).read_bytes(), data)

    def test_corrupted_download_is_not_published(self):
        with self.assertRaisesRegex(ValueError, "Downloaded Debian package checksum"):
            self.run_prepare(corrupt_download=True)
        self.assertFalse(any(self.destination.rglob("*.deb")))
        self.assertFalse(any(self.destination.rglob(".download-*")))

    def test_corrupted_cache_fails_instead_of_being_reused(self):
        self.run_prepare()
        (self.destination / "runtime-debs/runtime.deb").write_bytes(b"bad")
        with self.assertRaisesRegex(ValueError, "Cached Debian package checksum"):
            self.run_prepare()


if __name__ == "__main__":
    unittest.main()
