import hashlib
import importlib.util
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch


PROJECT = Path(__file__).resolve().parents[2]
SPEC = importlib.util.spec_from_file_location("build_payload", PROJECT / "offline/phase3/build-payload.py")
payload = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(payload)


def digest(data):
    return hashlib.sha256(data).hexdigest()


class OfficialInstallerTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.work = Path(self.temporary.name)
        self.phase = self.work / "phase3"
        self.phase.mkdir()
        self.installer = self.work / "LineInst.exe"
        self.installer.write_bytes(b"official installer")
        self.files = {
            "line/bin/26.6.0.4004/LINE.exe": b"line",
            "line/bin/26.6.0.4004/LineUnInst.exe": b"uninstaller-v",
            "line/bin/LineLauncher.exe": b"launcher",
            "line/bin/LineUnInst.exe": b"uninstaller-r",
            "line/Data/installLang.ini": b"installLang=th",
        }
        (self.phase / "payload-files.sha256").write_text(
            "".join(f"{digest(content)}  {name}\n" for name, content in self.files.items())
        )
        self.line = {
            "version": "26.6.0.4004",
            "official_installer": {
                "size_bytes": self.installer.stat().st_size,
                "sha256": digest(self.installer.read_bytes()),
            },
            "post_install_snapshot": {
                "member_counts": {"versioned_bin_files": 2},
                "versioned_bin_references": {
                    "LINE.exe": {"sha256": digest(b"line")},
                    "LineUnInst.exe": {"sha256": digest(b"uninstaller-v"), "size_bytes": 13},
                },
            },
        }
        self.phase_patch = patch.object(payload, "PHASE", self.phase)
        self.phase_patch.start()
        self.addCleanup(self.phase_patch.stop)

    def extract(self, corrupted=False):
        def fake_extract(command, check, stdout=None):
            self.assertTrue(check)
            if stdout is not None:
                stdout.write(b"uninstaller-runinstaller-v")
                return
            output = Path(next(arg[2:] for arg in command if arg.startswith("-o")))
            (output / "LINE.exe").write_bytes(b"wrong" if corrupted else b"line")
            (output / "LineLauncher.exe").write_bytes(b"launcher")

        with patch.object(payload.shutil, "which", return_value="/usr/bin/7z"), \
                patch.object(payload.subprocess, "run", side_effect=fake_extract):
            return payload.extract_official_installer(self.work / "stage", self.line, self.installer, self.work)

    def test_installer_files_are_mapped_and_verified(self):
        self.assertEqual(self.extract(), 5)
        for name, expected in self.files.items():
            self.assertEqual((self.work / "stage" / name).read_bytes(), expected)

    def test_modified_extracted_program_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "Installed LINE file differs"):
            self.extract(corrupted=True)

    def test_wrong_installer_is_rejected_before_extraction(self):
        self.installer.write_bytes(b"wrong")
        with patch.object(payload.subprocess, "run") as run:
            with self.assertRaisesRegex(ValueError, "installer checksum"):
                payload.extract_official_installer(self.work / "stage", self.line, self.installer, self.work)
            run.assert_not_called()


class EmojiFontTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.work = Path(self.temporary.name)
        self.phase = self.work / "phase3"
        self.phase.mkdir()
        self.emoji = {"path": "seguiemj.ttf", "size_bytes": 4, "sha256": digest(b"font")}
        self.iso_emoji = {"size_bytes": 8, "sha256": digest(b"iso-font")}
        self.versions = (self.emoji, self.iso_emoji)
        phase_patch = patch.object(payload, "PHASE", self.phase)
        phase_patch.start()
        self.addCleanup(phase_patch.stop)

    def test_existing_font_and_explicit_path_are_verified(self):
        default = self.work / "phase4/emoji-fonts/seguiemj.ttf"
        default.parent.mkdir(parents=True)
        default.write_bytes(b"font")
        self.assertEqual(payload.find_emoji_font("seguiemj.ttf", self.versions), default)
        supplied = self.work / "font.ttf"
        supplied.write_bytes(b"bad")
        with self.assertRaisesRegex(ValueError, "does not match a pinned version"):
            payload.find_emoji_font("seguiemj.ttf", self.versions, supplied)
        supplied.write_bytes(b"font")
        self.assertEqual(payload.find_emoji_font("seguiemj.ttf", self.versions, supplied), supplied)

    def test_font_extracted_from_iso_is_accepted(self):
        supplied = self.work / "windows/seguiemj.ttf"
        supplied.parent.mkdir()
        supplied.write_bytes(b"iso-font")
        self.assertEqual(payload.find_emoji_font("seguiemj.ttf", self.versions, supplied), supplied)
        supplied.write_bytes(b"bad-font")
        with self.assertRaisesRegex(ValueError, "does not match a pinned version"):
            payload.find_emoji_font("seguiemj.ttf", self.versions, supplied)

    def test_missing_font_fails_without_terminal(self):
        with patch.object(payload.sys.stdin, "isatty", return_value=False):
            with self.assertRaisesRegex(FileNotFoundError, "--emoji-font PATH"):
                payload.find_emoji_font("seguiemj.ttf", self.versions)

    def test_prompt_accepts_a_path_and_retries_missing_file(self):
        supplied = self.work / "font.ttf"
        supplied.write_bytes(b"font")
        with patch.object(payload.sys.stdin, "isatty", return_value=True), \
                patch("builtins.input", side_effect=[str(self.work / "missing"), str(supplied)]) as prompt, \
                patch("sys.stderr") as errors:
            self.assertEqual(payload.find_emoji_font("seguiemj.ttf", self.versions), supplied)
            self.assertEqual(prompt.call_count, 2)
            self.assertIn("not found", "".join(call.args[0] for call in errors.write.call_args_list))

    def test_prompt_accepts_font_placed_beside_script(self):
        beside_script = self.phase / "seguiemj.ttf"

        def place_font(_prompt):
            beside_script.write_bytes(b"font")
            return ""

        with patch.object(payload.sys.stdin, "isatty", return_value=True), \
                patch("builtins.input", side_effect=place_font):
            self.assertEqual(payload.find_emoji_font("seguiemj.ttf", self.versions), beside_script)


if __name__ == "__main__":
    unittest.main()
