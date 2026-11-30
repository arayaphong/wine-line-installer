# Plan: build the offline installer from a Windows ISO

Status: **partially implemented**. Wine build scripts can use an isolated
workspace, the payload builder can download the pinned LINE installer, and a
helper extracts verified Windows inputs from the supported ISO. Pinned Debian
runtime packages can be downloaded from Debian Snapshot, and a separate helper
recovers legacy Microsoft DLLs and catalogs. The ISO-only entry
script and the remaining input acquisition are not implemented.
This plan records the feasibility investigation of 2026-11-30 and the remaining work. The existing
[rebuild guide](../.agents/skills/line-offline-install/references/rebuild.md)
describes the workflow available today.

## Goal and contract

From a fresh checkout, one entry script should build the LINE 26.6.0.4004
offline `.run`. The user supplies the Windows ISO path; the script extracts
the pinned Segoe UI Emoji font from it and prepares the other inputs without
manual copying or extraction.
The build may require network access, build tools, sufficient disk space and
authorized access to input sources. Installing the resulting `.run` on the
supported Debian 13 amd64 target must not require network access.

The script must preserve the original LINE executable and upstream Soda runner,
apply Wine compatibility changes as source patches, and build a separate LINE
runner. It must not include account data or commit downloaded inputs, Wine
prefixes or generated installers.

## Feasibility and gates

| Input or step | Evidence and remaining uncertainty |
|---|---|
| Current build stages | [Runtime](phase2/build-runtime.sh), [payload](phase3/build-payload.py), and [.run packaging](phase5/build.sh) exist, but no entry script invokes them all and prepares their inputs. |
| Soda and media player | The pinned Soda archive and official media player ZIP were downloaded and their SHA-256 values matched the project pins. |
| LINE application | The official full installer downloaded on 2026-11-30 contains all 181 versioned program files plus the launcher and uninstaller matching the payload manifest. Its archive SHA-256 is pinned in the inventory and the payload builder can download and verify it. The URL is not versioned, so a future upstream change must fail closed; long-term availability is not guaranteed. |
| Windows inputs | [extract-windows.py](phase1/extract-windows.py) extracted the pinned WIM, its required Windows DLLs and catalogs, `msdelta.dll`, and the Windows emoji font from the examined ISO and checked their hashes. SP1 and KB inputs still require separate recovery. |
| Emoji font | [extract-windows.py](phase1/extract-windows.py) extracts the font from the supported ISO. [build-payload.py](phase3/build-payload.py) accepts it via `--emoji-font` as well as the [previously pinned font](phase4/emoji-fonts/SHA256SUMS), verifying each against its own inventory checksum. |
| Legacy Microsoft inputs | [prepare-legacy-microsoft.py](phase2/prepare-legacy-microsoft.py) downloads the pinned Windows 7 SP1 x86 and KB3140245 x86 packages, runs the SP1 extractor in a disposable Wine prefix, applies the KB PA30 deltas and verifies the recovered DLLs and catalogs. Recovery passed with locally cached, checksum-verified packages. It requires Microsoft Catalog HTTPS access; on the development network the domain returned a blocked-page certificate, so the fresh-download workflow remains unverified there. |
| Fonts and Debian packages | Noto Sans Thai 2.002 regular and bold and Noto Sans CJK regular 2.004 from official releases matched their pins. All 222 runtime and media-parser packages were downloaded from Debian Snapshot into an empty cache and matched their pinned SHA-256 values. |

The future entry script must pass the verified ISO font to the payload builder.
Do not treat unchecked font versions as interchangeable. Continue verifying
every program file from the official installer against its manifest.

## Implementation

1. **Define the entry point and prerequisites.** Add one script accepting the
   Windows ISO path as its required input. Check dependencies,
   architecture, available disk space and required network/source access
   before expensive work. Document supported ISO builds, tooling, permissions,
   build and output locations, and the difference between online build and
   offline installation. Do not assume Bottles is installed.
2. **Acquire and validate inputs.** Define a complete source and SHA-256
   inventory for Soda, LINE, the media player, Noto fonts, Microsoft update
   packages and all runtime and media-parser `.deb` files. Download into a
   local cache or isolated workspace and verify before use; revalidate cached
   files. Cover every file in the existing manifests, including
   `libxrandr2:amd64`. Report the missing source or checksum mismatch and stop
   without silently selecting a different version.
3. **Extract Windows and legacy inputs.** Inspect the ISO and select a
   supported WIM/ESD image; extract only the required DLLs, catalogs and font
   files. Obtain and extract the pinned SP1 and KB3140245 inputs, including
   PA30 recovery using [apply_delta.c](../scripts/apply_delta.c) and the
   required Microsoft `msdelta.dll`. Verify every extracted result against
   the applicable [inventory](phase1/inventory.json) and checksums. Reject
   unsupported images or mismatches with actionable diagnostics.
4. **Patch and build Wine in isolation.** Invoke
   [build-runtime.sh](phase2/build-runtime.sh) using the verified Soda archive.
   Adapt its workspace handling as necessary so it does not modify an
   existing user Wine checkout. It must check the pinned Valve revision and
   apply [patches 0001–0005](../patches/README.md), build the required Wine
   DLLs and X11 driver, and assemble a separate runner with the required Soda
   DLL export stubs. Preserve the upstream runner and check the driver's
   Debian 13 glibc compatibility.
5. **Build the payload and package the installer.** Supply the verified LINE,
   media, Microsoft and font inputs to [build-payload.py](phase3/build-payload.py),
   then invoke [build.sh](phase5/build.sh) with the freshly built runtime and
   verified Debian packages. Produce the `.run` and its matching checksum only
   after all stages succeed; never reuse an old output as a successful build.
6. **Document and test.** Update the README and rebuild guide to describe the
   actual entry command, prerequisites, source access, supported ISO, failure
   behavior and verification. Retain the detailed stage commands for debugging.

## Acceptance tests

- On a clean checkout with an empty input cache, run the entry script with the
  supported Windows ISO path. Verify all
  inputs against their pins, the patched runtime is built in that run, and the
  resulting `.run` and checksum are produced. Preserve the reference test
  evidence without committing downloaded assets or account data.
- Exercise missing source, inaccessible authorized source, unsupported ISO,
  missing input, corrupted download and corrupted cache. Each must fail
  explicitly without publishing a successful or stale installer.
- Run [phase5/verify.sh](phase5/verify.sh) against the fresh output on clean
  Debian with networking disabled. Verify `libxrandr2` before GUI fixtures,
  LINE and media player startup, Thai and fullwidth text, and color rendering
  of `🔮🔥🙏`.
- On GNOME XWayland with internal and external displays, drag LINE from the
  external display to the internal display, release it and drag it again.
  Verify it follows the pointer; also verify the patched window shadows stack
  correctly. This requires a real multi-display session, not only Xvfb.
- Use an account-free test for automated checks. Confirm real sign-in only
  after the account owner approves it and the chat list opens; never record QR
  codes, credentials or chat data.

Record which exact ISO, inputs, build environment, tests and checksums were
used. Compiler and packaging differences can change the output hash; matching
the reference `.run` byte for byte is not assumed without a separate
reproducibility test.
