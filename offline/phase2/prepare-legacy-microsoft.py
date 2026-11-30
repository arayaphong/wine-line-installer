#!/usr/bin/env python3
"""Recover the pinned Windows 7 DLLs and catalogs from Microsoft packages."""

from argparse import ArgumentParser
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile


PROJECT = Path(__file__).resolve().parents[2]
INVENTORY = PROJECT / "offline/phase1/inventory.json"
GDIPLUS = "x86_microsoft.windows.gdiplus_6595b64144ccf1df_1.1.7601.17514_none_72d18a4386696c80/gdiplus.dll"
FOUNDATION = "microsoft-windows-foundation-package~31bf3856ad364e35~x86~~6.1.7601.17514.cat"
KB_CATALOG = "package_1_for_kb3140245~31bf3856ad364e35~x86~~6.1.1.0.cat"
WINHTTP_MANIFEST = "x86_microsoft.windows.winhttp_31bf3856ad364e35_5.1.7601.23375_none_5ef020609ae7c078.manifest"


def verify(path, expected):
    with path.open("rb") as source:
        digest = hashlib.file_digest(source, "sha256").hexdigest()
    if path.stat().st_size != expected["size_bytes"] or digest != expected["sha256"]:
        raise ValueError(f"Microsoft input does not match the pinned checksum: {path.name}")


def download(entry, target):
    subprocess.run(
        ["curl", "--fail", "--location", "--silent", "--show-error", "--proto", "=https",
         "--proto-redir", "=https", "--retry", "2", entry["url"], "-o", str(target)],
        check=True,
    )
    verify(target, entry)


def extract_member(archive, member, target):
    target.parent.mkdir(parents=True, exist_ok=True)
    with target.open("xb") as output:
        subprocess.run(["7z", "x", "-so", str(archive), member], stdout=output, check=True)
    if not target.stat().st_size:
        raise ValueError(f"Microsoft package member is empty or missing: {member}")


def compile_delta(workspace, target):
    build = workspace / "build"
    source = workspace / "valve-wine"
    subprocess.run(
        [str(build / "tools/winegcc/winegcc"), "-o", str(target), "--wine-objdir", str(build),
         "-b", "x86_64-windows", "-mconsole", f"-I{source / 'include'}",
         f"-I{source / 'include/msvcrt'}", f"-I{build / 'include'}", "-D_UCRT",
         str(PROJECT / "scripts/apply_delta.c"),
         str(build / "dlls/winecrt0/x86_64-windows/libwinecrt0.a"),
         str(build / "dlls/ucrtbase/x86_64-windows/libucrtbase.a"),
         str(build / "dlls/kernel32/x86_64-windows/libkernel32.a"),
         str(build / "dlls/ntdll/x86_64-windows/libntdll.a"),
         str(build / "libs/compiler-rt/x86_64-windows/libcompiler-rt.a")],
        cwd=target.parent, check=True,
    )


def prepare(wine, workspace, msdelta, destination):
    for command in ("curl", "7z", "xvfb-run", "xauth", "Xvfb"):
        if not shutil.which(command):
            raise FileNotFoundError(f"{command} is required to recover the Microsoft packages")
    wine = wine.resolve(strict=True)
    workspace = workspace.resolve(strict=True)
    msdelta = msdelta.resolve(strict=True)
    destination = destination.resolve()
    server = wine.parent / "wineserver"
    if not wine.is_file() or not server.is_file() or not (workspace / "build/tools/winegcc/winegcc").is_file():
        raise FileNotFoundError("The patched Wine runner or its Wine build tools are missing")
    if destination.exists():
        raise FileExistsError(f"Microsoft input destination already exists: {destination}")
    inventory = json.loads(INVENTORY.read_text())
    verify(msdelta, inventory["windows_image"]["msdelta"])
    expected = {Path(entry["path"]).name: entry for entry in inventory["dll_and_catalogs"]["microsoft_x86"]}
    with tempfile.TemporaryDirectory(prefix=".legacy-inputs-", dir=destination.parent) as temporary:
        work = Path(temporary)
        sp1 = work / "sp1.exe"
        msu = work / "kb3140245.msu"
        download(inventory["legacy_microsoft"]["sp1_x86"], sp1)
        download(inventory["legacy_microsoft"]["kb3140245_x86"], msu)

        prefix = work / "wine-prefix"
        home = work / "home"
        home.mkdir()
        environment = os.environ.copy()
        environment.update(HOME=str(home), WINEPREFIX=str(prefix), WINEARCH="win64",
                           WINEDEBUG="-all", WINEDLLOVERRIDES="")
        sp1_output = work / "sp1"
        sp1_output.mkdir()
        windows_output = "Z:" + str(sp1_output).replace("/", "\\")
        try:
            subprocess.run(["xvfb-run", "-a", str(wine), str(sp1), f"/x:{windows_output}"],
                           env=environment, timeout=900, check=True)
            stage = work / "inputs/ms-dlls/x86"
            sp1_cab = sp1_output / "windows6.1-KB976932-X86.cab"
            extract_member(sp1_cab, GDIPLUS, stage / "gdiplus.dll")
            extract_member(sp1_cab, FOUNDATION, stage / "catroot" / FOUNDATION)
            verify(stage / "gdiplus.dll", expected["gdiplus.dll"])
            verify(stage / "catroot" / FOUNDATION, expected[FOUNDATION])

            kb_cab = work / "kb3140245.cab"
            extract_member(msu, "Windows6.1-KB3140245-x86.cab", kb_cab)
            delta = work / "delta"
            delta.mkdir()
            for name in (WINHTTP_MANIFEST, "0", "1", KB_CATALOG):
                extract_member(kb_cab, name, delta / name)
            verify(delta / KB_CATALOG, expected[KB_CATALOG])
            shutil.copyfile(msdelta, delta / "msdelta.dll")
            compile_delta(workspace, delta / "apply_delta.exe")
            environment["WINEDLLOVERRIDES"] = "msdelta=n"
            subprocess.run([str(wine), "apply_delta.exe", WINHTTP_MANIFEST, "0", "winhttp.dll"],
                           cwd=delta, env=environment, timeout=300, check=True)
            subprocess.run([str(wine), "apply_delta.exe", "winhttp.dll", "1", "webio.dll"],
                           cwd=delta, env=environment, timeout=300, check=True)
            for name in ("winhttp.dll", "webio.dll"):
                verify(delta / name, expected[name])
                shutil.copyfile(delta / name, stage / name)
            shutil.copyfile(delta / KB_CATALOG, stage / "catroot" / KB_CATALOG)
        finally:
            if prefix.exists():
                result = subprocess.run([str(server), "-k"], env=environment, check=False)
                if result.returncode:
                    print("Wine server was not signalled; waiting for any remaining server to exit.",
                          file=sys.stderr)
                subprocess.run([str(server), "-w"], env=environment, timeout=30, check=True)
        (work / "inputs").rename(destination)
    print(f"Verified legacy Microsoft inputs: {destination}")


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("wine", type=Path, help="Patched Wine executable")
    parser.add_argument("workspace", type=Path, help="Wine source and build workspace")
    parser.add_argument("msdelta", type=Path, help="Verified x64 msdelta.dll from the Windows image")
    parser.add_argument("destination", type=Path, help="New directory for the verified inputs")
    args = parser.parse_args()
    prepare(args.wine, args.workspace, args.msdelta, args.destination)
