# Plan: build the offline installer from a Windows ISO

Status: **planned, not implemented**. This plan records the feasibility
investigation of 2026-11-30 and the remaining work. The existing
[rebuild guide](../.agents/skills/line-offline-install/references/rebuild.md)
describes the workflow available today.

## Goal and contract

From a fresh checkout, one entry script should build the LINE 26.6.0.4004
offline `.run`. The Windows ISO path is the only file path the user supplies;
the script prepares all other inputs without manual copying or extraction.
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
| LINE application | The local private archive contains a `LINE.exe` matching the pinned hash. The documented archive link redirected to Google sign-in without authentication; automatic access on a fresh machine is not established. The current official bootstrapper has a different hash from the pinned bootstrapper; its installed application version was not verified. |
| Windows inputs | The previously used Windows 11 build `10.0.26100.9457` WIM image 1 supplied a matching `mfplat.dll`. Extraction from a user-supplied ISO and matching all required DLLs and catalogs have not been verified. |
| Emoji font | The examined WIM's `seguiemj.ttf` has SHA-256 `451df9bb5546055af625ff86aa72695df43e8e170b4c6c1316fe44e9c7a22f7c`, not the [pinned font](phase4/emoji-fonts/SHA256SUMS) hash `7c0244dd8eeb7c6bdecdfc3f9e59833527fc18a66d0295ce47339069692a2b4f`. Its rendering equivalence has not been tested. |
| Legacy Microsoft inputs | Official Microsoft Catalog download links exist for Windows 7 SP1 x86 and KB3140245 x86. Local extracted inputs exist, but automatic download and extraction, including KB PA30 delta recovery, have not been proven end to end. |
| Fonts and Debian packages | Noto Sans Thai 2.002 regular and bold and Noto Sans CJK regular 2.004 from official releases matched their pins. Some Debian package URLs were checked, but availability and hashes for the complete package set have not been verified. |

Two decisions gate a claim that the ISO-only fresh build works:

1. Establish an authorized, automatically accessible source for the pinned LINE
   program files on a fresh machine. A pre-existing local cache or a private
   archive requiring an unproven login does not satisfy this requirement. Do
   not substitute the current bootstrapper or a different LINE version without
   verifying the complete payload against the manifest.
2. Locate an authorized source for the pinned emoji font, or explicitly qualify
   a font from a supported ISO with rendering tests and update its pin and
   documentation. Do not treat different hashes as interchangeable.

If either gate remains unresolved, report the limitation and fail clearly
rather than claiming a complete fresh build.

## Implementation

1. **Define the entry point and prerequisites.** Add one script accepting the
   Windows ISO path as its only required file-path input. Check dependencies,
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

- On a clean checkout with an empty input cache, run the entry script with only
  the supported Windows ISO path and the documented prerequisites. Verify all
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
