import hashlib
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch


PROJECT = Path(__file__).resolve().parents[2]
SPEC = importlib.util.spec_from_file_location("extract_windows", PROJECT / "offline/phase1/extract-windows.py")
extract_windows = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(extract_windows)


def pin(data):
    return {"size_bytes": len(data), "sha256": hashlib.sha256(data).hexdigest()}


X86_CATALOG = (
    "Microsoft-Windows-Client-Desktop-Required-WOW64-Package0010~"
    "31bf3856ad364e35~amd64~~10.0.26100.9457.cat"
)


class ExtractWindowsTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.work = Path(self.temporary.name)
        self.iso = self.work / "windows.iso"
        self.iso.write_bytes(b"iso")
        self.destination = self.work / "windows-inputs"
        self.inventory = {
            "windows_image": {
                **pin(b"wim"),
                "path_in_iso": "sources/install.wim",
                "image_index": 1,
                "msdelta": pin(b"delta"),
                "emoji_font": pin(b"emoji"),
            },
            "dll_and_catalogs": {
                "microsoft_x86": [
                    {"path": "ms-dlls/x86/dwmapi.dll", **pin(b"dwm")},
                    {"path": "ms-dlls/x86/msimg32.dll", **pin(b"img")},
                    {"path": f"ms-dlls/x86/catroot/{X86_CATALOG}", **pin(b"cat")},
                ],
                "microsoft_x64_on_disk": [{"path": "ms-dlls/x64-ondisk/mfplat.dll", **pin(b"dll")}],
            },
        }
        (self.work / "inventory.json").write_text(json.dumps(self.inventory))
        phase = patch.object(extract_windows, "PHASE", self.work)
        phase.start()
        self.addCleanup(phase.stop)

    def run_extract(self, bad_image=False, bad_dll=False):
        members = {
            "sources/install.wim": b"bad" if bad_image else b"wim",
            "1/Windows/SysWOW64/dwmapi.dll": b"dwm",
            "1/Windows/SysWOW64/msimg32.dll": b"img",
            f"1/{extract_windows.CATROOT}/{X86_CATALOG}": b"cat",
            "1/Windows/System32/mfplat.dll": b"bad" if bad_dll else b"dll",
            "1/Windows/System32/msdelta.dll": b"delta",
            "1/Windows/Fonts/seguiemj.ttf": b"emoji",
        }

        def fake_extract(command, stdout, check):
            self.assertTrue(check)
            stdout.write(members[command[-1]])

        with patch.object(extract_windows.shutil, "which", return_value="/usr/bin/7z"), \
                patch.object(extract_windows.subprocess, "run", side_effect=fake_extract):
            extract_windows.extract(self.iso, self.destination)

    def test_extracts_only_verified_windows_inputs(self):
        self.run_extract()
        self.assertEqual((self.destination / "ms-dlls/x64-ondisk/mfplat.dll").read_bytes(), b"dll")
        self.assertEqual((self.destination / "windows/msdelta.dll").read_bytes(), b"delta")
        self.assertEqual((self.destination / "windows/seguiemj.ttf").read_bytes(), b"emoji")

    def test_mismatched_image_does_not_publish_inputs(self):
        with self.assertRaisesRegex(ValueError, "pinned checksum"):
            self.run_extract(bad_image=True)
        self.assertFalse(self.destination.exists())
        self.assertFalse(any(self.work.glob(".windows-inputs-*")))

    def test_mismatched_image_file_does_not_publish_inputs(self):
        with self.assertRaisesRegex(ValueError, "pinned checksum"):
            self.run_extract(bad_dll=True)
        self.assertFalse(self.destination.exists())
        self.assertFalse(any(self.work.glob(".windows-inputs-*")))

    def test_existing_destination_is_not_overwritten(self):
        self.destination.mkdir()
        sentinel = self.destination / "keep"
        sentinel.write_bytes(b"existing")
        with self.assertRaises(FileExistsError):
            self.run_extract()
        self.assertEqual(sentinel.read_bytes(), b"existing")


if __name__ == "__main__":
    unittest.main()
