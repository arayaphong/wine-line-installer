#!/usr/bin/env python3
"""Download the pinned Debian runtime packages from Debian Snapshot."""

from argparse import ArgumentParser
import hashlib
from pathlib import Path, PurePosixPath
import re
import shutil
import subprocess
import tempfile


PHASE = Path(__file__).resolve().parent
GROUPS = ("runtime-debs", "media-parser-debs")


def read_manifest(path, hash_length):
    entries = {}
    for row in path.read_text().splitlines():
        digest, separator, name = row.partition("  ")
        if not separator or not re.fullmatch(rf"[0-9a-f]{{{hash_length}}}", digest) or name in entries:
            raise ValueError(f"Invalid or duplicate manifest entry in {path}: {row}")
        entries[name] = digest
    if not entries:
        raise ValueError(f"Empty manifest: {path}")
    return entries


def file_sha256(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def prepare(destination):
    if not shutil.which("curl"):
        raise FileNotFoundError("curl is required to download the Debian packages")
    sources = read_manifest(PHASE / "debian-snapshot-sha1s.txt", 40)
    manifests = {group: read_manifest(PHASE / group / "SHA256SUMS", 64) for group in GROUPS}
    expected_names = {f"{group}/{name}" for group, files in manifests.items() for name in files}
    if sources.keys() != expected_names:
        raise ValueError("Debian Snapshot source list does not match the pinned package manifests")
    for name in expected_names:
        path = PurePosixPath(name)
        if len(path.parts) != 2 or path.parts[0] not in GROUPS or not path.name.endswith(".deb"):
            raise ValueError(f"Invalid Debian package name: {name}")

    for group, files in manifests.items():
        target_dir = destination / group
        target_dir.mkdir(parents=True, exist_ok=True)
        extras = {path.name for path in target_dir.glob("*.deb")} - files.keys()
        if extras:
            raise ValueError(f"Unexpected Debian packages in {target_dir}: {', '.join(sorted(extras))}")
        for name, digest in files.items():
            target = target_dir / name
            if target.is_symlink() or (target.exists() and not target.is_file()):
                raise ValueError(f"Invalid Debian package cache entry: {target}")
            if target.exists():
                if file_sha256(target) != digest:
                    raise ValueError(f"Cached Debian package checksum differs: {target}")
                continue
            print(f"Downloading {group}/{name}", flush=True)
            temporary = None
            try:
                with tempfile.NamedTemporaryFile(prefix=".download-", dir=target_dir, delete=False) as output:
                    temporary = Path(output.name)
                subprocess.run(
                    ["curl", "--fail", "--location", "--silent", "--show-error", "--proto", "=https",
                     "--proto-redir", "=https", "--retry", "2",
                     f"https://snapshot.debian.org/file/{sources[f'{group}/{name}']}", "-o", str(temporary)],
                    check=True,
                )
                if file_sha256(temporary) != digest:
                    raise ValueError(f"Downloaded Debian package checksum differs: {name}")
                temporary.replace(target)
            finally:
                if temporary is not None:
                    temporary.unlink(missing_ok=True)
        source_manifest = PHASE / group / "SHA256SUMS"
        target_manifest = target_dir / "SHA256SUMS"
        if target_manifest.is_symlink() or (target_manifest.exists() and
                                             target_manifest.read_bytes() != source_manifest.read_bytes()):
            raise ValueError(f"Debian package manifest differs: {target_manifest}")
        if not target_manifest.exists():
            shutil.copyfile(source_manifest, target_manifest)
    print("Verified all pinned Debian runtime and media-parser packages.")


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("destination", type=Path, help="Directory for runtime-debs and media-parser-debs")
    args = parser.parse_args()
    prepare(args.destination.resolve())
