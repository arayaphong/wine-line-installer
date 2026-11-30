#!/usr/bin/env python3
"""Build the offline LINE payload from pinned program files and local assets."""

from argparse import ArgumentParser
import gzip
import hashlib
import json
from pathlib import Path, PurePosixPath
import shutil
import subprocess
import sys
import tarfile
import tempfile
from zipfile import ZipFile


PHASE = Path(__file__).resolve().parent
PROJECT = PHASE.parents[1]
PROGRAM_EXTRAS = {
    PurePosixPath("bin/LineLauncher.exe"),
    PurePosixPath("bin/LineUnInst.exe"),
    PurePosixPath("Data/installLang.ini"),
}


def sha256(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def verify_emoji_font(path, versions):
    if not path.is_file():
        raise FileNotFoundError(f"Segoe UI Emoji font not found: {path}")
    size = path.stat().st_size
    digest = sha256(path)
    if not any(size == version["size_bytes"] and digest == version["sha256"] for version in versions):
        raise ValueError(f"Segoe UI Emoji font does not match a pinned version: {path}")
    return path


def find_emoji_font(name, versions, supplied=None):
    default = PHASE.parent / "phase4/emoji-fonts" / name
    beside_script = PHASE / name
    if supplied is not None:
        return verify_emoji_font(supplied.expanduser(), versions)
    if default.exists():
        return verify_emoji_font(default, versions)
    if beside_script.exists():
        return verify_emoji_font(beside_script, versions)
    if not sys.stdin.isatty():
        raise FileNotFoundError(
            f"Missing Segoe UI Emoji font. Supply --emoji-font PATH or place {name} beside {PHASE / 'build-payload.py'}."
        )
    while True:
        try:
            answer = input(
                f"Segoe UI Emoji ({name}, a pinned version) is required.\n"
                f"Enter its path, or place it at {beside_script} and press Enter: "
            ).strip()
        except EOFError as error:
            raise RuntimeError("Segoe UI Emoji font input was cancelled") from error
        path = Path(answer).expanduser() if answer else beside_script
        try:
            return verify_emoji_font(path, versions)
        except (FileNotFoundError, ValueError) as error:
            print(error, file=sys.stderr)


def extract_program(stage, line):
    version = line["version"]
    source = line["post_install_snapshot"]
    snapshot = PROJECT / source["path"]
    if sha256(snapshot) != source["sha256"]:
        raise ValueError("LINE snapshot checksum differs from the phase 1 inventory")

    references = source["versioned_bin_references"]
    source_root = PurePosixPath(references["LINE.exe"]["archive_member"]).parents[2]
    selected = set()
    versioned_count = 0
    versioned_bytes = 0
    with subprocess.Popen(["unzstd", "-c", str(snapshot)], stdout=subprocess.PIPE) as decoder:
        with tarfile.open(fileobj=decoder.stdout, mode="r|") as contents:
            for member in contents:
                path = PurePosixPath(member.name)
                if not path.is_relative_to(source_root) or member.isdir():
                    continue
                relative = path.relative_to(source_root)
                versioned = relative.parts[:2] == ("bin", version)
                if not versioned and relative not in PROGRAM_EXTRAS:
                    continue
                if ".." in relative.parts or not member.isfile() or relative in selected:
                    raise ValueError(f"Unexpected snapshot entry: {relative}")
                target = stage / "line" / relative
                target.parent.mkdir(parents=True, exist_ok=True)
                with contents.extractfile(member) as original, target.open("xb") as output:
                    shutil.copyfileobj(original, output)
                selected.add(relative)
                if versioned:
                    versioned_count += 1
                    versioned_bytes += member.size
        # The compressed stream may have archive padding after the end-of-tar marker.
        while decoder.stdout.read(1024 * 1024):
            pass
        if decoder.wait() != 0:
            raise RuntimeError("Could not decompress the LINE snapshot")

    counts = source["member_counts"]
    if (versioned_count, versioned_bytes) != (counts["versioned_bin_files"], counts["versioned_bin_bytes"]):
        raise ValueError("Versioned LINE files differ from the phase 1 inventory")
    if not PROGRAM_EXTRAS <= selected or (stage / "line/Data/installLang.ini").read_bytes() != b"installLang=th":
        raise ValueError("Unexpected launcher, uninstaller, or installation language files")
    for name, expected in references.items():
        if sha256(stage / "line/bin" / version / name) != expected["sha256"]:
            raise ValueError(f"LINE file checksum differs from the phase 1 inventory: {name}")
    return len(selected)


def copy_installed_program(stage, line, installed_dir, *, installer_layout=False):
    source = installed_dir.resolve(strict=True)
    version = line["version"]
    entries = {}
    for row in (PHASE / "payload-files.sha256").read_text().splitlines():
        digest, _, name = row.partition("  ")
        if not name.startswith("line/"):
            continue
        relative = PurePosixPath(name).relative_to("line")
        if (
            ".." in relative.parts
            or relative in entries
            or (relative.parts[:2] != ("bin", version) and relative not in PROGRAM_EXTRAS)
        ):
            raise ValueError(f"Unexpected program manifest entry: {name}")
        entries[relative] = digest

    snapshot = line["post_install_snapshot"]
    expected_count = snapshot["member_counts"]["versioned_bin_files"] + len(PROGRAM_EXTRAS)
    if len(entries) != expected_count or not PROGRAM_EXTRAS <= entries.keys():
        raise ValueError("The pinned program manifest is incomplete")
    for name, reference in snapshot["versioned_bin_references"].items():
        if entries.get(PurePosixPath("bin", version, name)) != reference["sha256"]:
            raise ValueError(f"Program manifest differs from the phase 1 inventory: {name}")

    for relative, digest in entries.items():
        target = stage / "line" / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        if relative == PurePosixPath("Data/installLang.ini"):
            target.write_bytes(b"installLang=th")
        else:
            source_relative = relative
            if installer_layout:
                if relative.name == "LineUnInst.exe":
                    variant = "versioned.exe" if relative.parts[:2] == ("bin", version) else "root.exe"
                    source_relative = PurePosixPath(".line-uninstallers", variant)
                elif relative.parts[:2] == ("bin", version):
                    source_relative = PurePosixPath(*relative.parts[2:])
                else:
                    source_relative = PurePosixPath(relative.name)
            original = (source / source_relative).resolve(strict=True)
            if not original.is_relative_to(source) or not original.is_file():
                raise ValueError(f"Program file is outside the selected installation: {relative}")
            shutil.copyfile(original, target)
        if sha256(target) != digest:
            raise ValueError(f"Installed LINE file differs from the pinned version: {relative}")
    return len(entries)


def extract_official_installer(stage, line, installer, work):
    expected = line["official_installer"]
    if installer.stat().st_size != expected["size_bytes"] or sha256(installer) != expected["sha256"]:
        raise ValueError("Official LINE installer checksum differs from the phase 1 inventory")
    if not shutil.which("7z"):
        raise FileNotFoundError("7z is required to extract the official LINE installer")
    extracted = work / "official-installer"
    extracted.mkdir()
    subprocess.run(
        ["7z", "x", "-y", "-aos", "-bso0", "-bsp0", f"-o{extracted}", str(installer.resolve())],
        check=True,
    )
    # NSIS stores two different uninstallers under the same name.
    combined = work / "uninstallers"
    with combined.open("wb") as output:
        subprocess.run(["7z", "x", "-so", str(installer.resolve()), "LineUnInst.exe"],
                       stdout=output, check=True)
    size = line["post_install_snapshot"]["versioned_bin_references"]["LineUnInst.exe"]["size_bytes"]
    if combined.stat().st_size != size * 2:
        raise ValueError("Unexpected LINE uninstaller entries in the official installer")
    variants = extracted / ".line-uninstallers"
    variants.mkdir()
    with combined.open("rb") as source:
        (variants / "root.exe").write_bytes(source.read(size))
        (variants / "versioned.exe").write_bytes(source.read(size))
    return copy_installed_program(stage, line, extracted, installer_layout=True)


def extract_media_player(stage, media, media_player_zip):
    archive = media["archive"]
    source = media_player_zip or (PROJECT / archive["path"])
    if not source.is_file():
        raise FileNotFoundError(f"Missing official media player archive at {source}. Use --media-player-zip.")
    if source.stat().st_size != archive["size_bytes"] or sha256(source) != archive["sha256"]:
        raise ValueError("Media player archive checksum differs from the phase 1 inventory")
    manifest = PROJECT / media["manifest"]
    if sha256(manifest) != media["manifest_sha256"]:
        raise ValueError("Media player manifest checksum differs from the phase 1 inventory")

    destination = stage / "line-media-player" / media["version"]
    seen = set()
    total_bytes = 0
    with ZipFile(source) as zipped:
        for row in manifest.read_text().splitlines():
            digest, _, name = row.partition("  ")
            relative = PurePosixPath(name)
            if not name or relative.is_absolute() or ".." in relative.parts or relative in seen:
                raise ValueError(f"Unexpected media player manifest entry: {name}")
            target = destination / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            with zipped.open(name) as original, target.open("xb") as output:
                shutil.copyfileobj(original, output)
            if sha256(target) != digest:
                raise ValueError(f"Media player file differs from the pinned version: {relative}")
            total_bytes += target.stat().st_size
            seen.add(relative)

    if (len(seen), total_bytes) != (media["program_files"], media["program_bytes"]):
        raise ValueError("Media player files differ from the phase 1 inventory")
    if sha256(destination / "LineMediaPlayer.exe") != media["executable_sha256"]:
        raise ValueError("Media player executable checksum differs from the phase 1 inventory")
    return len(seen)


def build(installed_line_dir=None, media_player_zip=None, line_installer=None, download_line_installer=False,
          emoji_font=None):
    if sum((installed_line_dir is not None, line_installer is not None, download_line_installer)) > 1:
        raise ValueError("Select only one LINE program source")
    inventory = json.loads((PHASE.parent / "phase1/inventory.json").read_text())
    line = inventory["line_payload"]
    emoji = next(entry for entry in inventory["font_candidates"] if entry["role_in_test_set"] == "color-probe")
    emoji_name = Path(emoji["path"]).name
    emoji_versions = (emoji, inventory["windows_image"]["emoji_font"])
    emoji_source = find_emoji_font(emoji_name, emoji_versions, emoji_font)
    archive_name = f"line-{line['version']}.payload.tar.gz"
    dlls = inventory["dll_and_catalogs"]
    support_files = dlls["microsoft_x86"] + dlls["microsoft_x64_on_disk"]

    with tempfile.TemporaryDirectory(prefix=".payload-", dir=PHASE) as temporary:
        work = Path(temporary)
        stage = work / "files"
        if download_line_installer:
            line_installer = work / "LineInst.exe"
            subprocess.run(
                ["curl", "--fail", "--location", "--silent", "--show-error", "--proto", "=https",
                 "--proto-redir", "=https", line["official_installer"]["url"], "-o", str(line_installer)],
                check=True,
            )
        if line_installer is not None:
            program_files = extract_official_installer(stage, line, line_installer, work)
        elif installed_line_dir is not None:
            program_files = copy_installed_program(stage, line, installed_line_dir)
        else:
            program_files = extract_program(stage, line)
        media_files = extract_media_player(stage, line["media_player"], media_player_zip)
        for entry in support_files:
            source = PROJECT / entry["path"]
            if source.stat().st_size != entry["size_bytes"] or sha256(source) != entry["sha256"]:
                raise ValueError(f"DLL or catalog differs from the phase 1 inventory: {entry['path']}")
            target = stage / entry["path"]
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source, target)

        thai_source = PHASE.parent / "phase4/thai-fonts"
        thai_target = stage / "fonts/thai"
        thai_target.mkdir(parents=True)
        for entry in inventory["font_candidates"]:
            if entry["role_in_test_set"] == "thai-sample":
                source = thai_source / Path(entry["path"]).name
                if sha256(source) != entry["sha256"]:
                    raise ValueError(f"Thai font differs from the phase 1 inventory: {source.name}")
                shutil.copyfile(source, thai_target / source.name)
        shutil.copyfile(thai_source / "OFL.txt", thai_target / "OFL.txt")

        emoji_target = stage / "fonts/emoji"
        emoji_target.mkdir(parents=True)
        shutil.copyfile(emoji_source, emoji_target / emoji_name)
        verify_emoji_font(emoji_target / emoji_name, emoji_versions)

        cjk_fonts = [entry for entry in inventory["font_candidates"]
                     if entry["role_in_test_set"] == "fullwidth-fallback"]
        if len(cjk_fonts) != 1 or Path(cjk_fonts[0]["path"]).name != "NotoSansCJK-Regular.ttc":
            raise ValueError("The phase 1 inventory must pin the fullwidth fallback font")
        cjk = cjk_fonts[0]
        cjk_source = PHASE.parent / "phase4/cjk-fonts"
        cjk_font = cjk_source / Path(cjk["path"]).name
        cjk_license = cjk_source / "OFL.txt"
        if cjk_font.stat().st_size != cjk["size_bytes"] or sha256(cjk_font) != cjk["sha256"]:
            raise ValueError("CJK font differs from the phase 1 inventory: NotoSansCJK-Regular.ttc")
        if sha256(cjk_license) != cjk["license_sha256"]:
            raise ValueError("CJK license differs from the phase 1 inventory: OFL.txt")
        cjk_target = stage / "fonts/cjk"
        cjk_target.mkdir(parents=True)
        shutil.copyfile(cjk_font, cjk_target / cjk_font.name)
        shutil.copyfile(cjk_license, cjk_target / cjk_license.name)

        files = sorted(path for path in stage.rglob("*") if path.is_file())
        index = stage / "SHA256SUMS"
        index.write_text("".join(f"{sha256(path)}  {path.relative_to(stage).as_posix()}\n" for path in files))
        archive = work / archive_name
        with archive.open("wb") as output:
            with gzip.GzipFile(fileobj=output, mode="wb", filename="", mtime=0) as compressed:
                with tarfile.open(fileobj=compressed, mode="w|") as payload:
                    for path in [index, *files]:
                        entry = payload.gettarinfo(str(path), arcname=path.relative_to(stage).as_posix())
                        entry.uid = entry.gid = entry.mtime = 0
                        entry.uname = entry.gname = ""
                        entry.mode = 0o755 if path.suffix.lower() == ".exe" else 0o644
                        with path.open("rb") as stream:
                            payload.addfile(entry, stream)
        archive_checksum = work / f"{archive_name}.sha256"
        archive_checksum.write_text(f"{sha256(archive)}  {archive_name}\n")
        archive.replace(PHASE / archive_name)
        archive_checksum.replace(PHASE / archive_checksum.name)
        index.replace(PHASE / "payload-files.sha256")
    print(f"Packed {program_files} LINE files, {media_files} media player files, "
          f"{len(support_files)} Microsoft DLL/catalog files, and Thai, emoji and CJK fonts")


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group()
    source.add_argument(
        "--installed-line-dir", type=Path,
        help="AppData/Local/LINE directory from a clean installation of the pinned LINE version",
    )
    source.add_argument(
        "--line-installer", type=Path,
        help="Official LINE installer matching the pinned phase 1 checksum",
    )
    source.add_argument(
        "--download-line-installer", action="store_true",
        help="Download and verify the pinned official LINE installer",
    )
    parser.add_argument(
        "--media-player-zip", type=Path,
        help="Official ZIP for the pinned LineMediaPlayer version, if stored outside baseline/inputs",
    )
    parser.add_argument(
        "--emoji-font", type=Path,
        help="Path to the licensed Segoe UI Emoji font matching the pinned phase 1 checksum",
    )
    args = parser.parse_args()
    build(args.installed_line_dir, args.media_player_zip, args.line_installer, args.download_line_installer,
          args.emoji_font)
