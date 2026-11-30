#!/usr/bin/env python3
"""Extract and verify the project's Windows image inputs from an ISO."""

from argparse import ArgumentParser
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import tempfile


PHASE = Path(__file__).resolve().parent
CATROOT = "Windows/System32/CatRoot/{F750E6C3-38EE-11D1-85E5-00C04FC295EE}"


def extract_member(archive, member, target, expected):
    target.parent.mkdir(parents=True, exist_ok=True)
    with target.open("xb") as output:
        subprocess.run(["7z", "x", "-so", str(archive), member], stdout=output, check=True)
    with target.open("rb") as source:
        digest = hashlib.file_digest(source, "sha256").hexdigest()
    if target.stat().st_size != expected["size_bytes"] or digest != expected["sha256"]:
        raise ValueError(f"Windows image input does not match the pinned checksum: {member}")


def image_files(inventory):
    dlls = inventory["dll_and_catalogs"]
    x86_catalog = (
        "Microsoft-Windows-Client-Desktop-Required-WOW64-Package0010~"
        "31bf3856ad364e35~amd64~~10.0.26100.9457.cat"
    )
    x86_sources = {
        "dwmapi.dll": "Windows/SysWOW64/dwmapi.dll",
        "msimg32.dll": "Windows/SysWOW64/msimg32.dll",
        x86_catalog: f"{CATROOT}/{x86_catalog}",
    }
    found = set()
    for entry in dlls["microsoft_x86"]:
        target = Path(entry["path"])
        if target.name in x86_sources:
            if target.name in found:
                raise ValueError(f"Duplicate Windows image input: {target.name}")
            found.add(target.name)
            yield entry, x86_sources[target.name], target
    if found != x86_sources.keys():
        raise ValueError("The inventory is missing a required x86 Windows image input")
    for entry in dlls["microsoft_x64_on_disk"]:
        target = Path(entry["path"])
        source = f"{CATROOT}/{target.name}" if target.suffix.lower() == ".cat" else f"Windows/System32/{target.name}"
        yield entry, source, target


def extract(iso, destination):
    if not shutil.which("7z"):
        raise FileNotFoundError("7z is required to extract the Windows ISO and image")
    iso = iso.resolve(strict=True)
    destination = destination.resolve()
    if not iso.is_file():
        raise ValueError(f"Windows ISO is not a regular file: {iso}")
    if destination.exists():
        raise FileExistsError(f"Windows input destination already exists: {destination}")
    inventory = json.loads((PHASE / "inventory.json").read_text())
    image = inventory["windows_image"]
    with tempfile.TemporaryDirectory(prefix=".windows-inputs-", dir=destination.parent) as temporary:
        work = Path(temporary)
        wim = work / "install.wim"
        extract_member(iso, image["path_in_iso"], wim, image)
        stage = work / "inputs"
        index = image["image_index"]
        for expected, source, target in image_files(inventory):
            extract_member(wim, f"{index}/{source}", stage / target, expected)
        extract_member(wim, f"{index}/Windows/System32/msdelta.dll",
                       stage / "windows/msdelta.dll", image["msdelta"])
        extract_member(wim, f"{index}/Windows/Fonts/seguiemj.ttf",
                       stage / "windows/seguiemj.ttf", image["emoji_font"])
        stage.rename(destination)
    print(f"Verified Windows image inputs: {destination}")


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("iso", type=Path, help="Windows ISO containing the pinned install.wim")
    parser.add_argument("destination", type=Path, help="New directory for the verified inputs")
    args = parser.parse_args()
    extract(args.iso, args.destination)
