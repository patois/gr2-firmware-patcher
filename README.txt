GR-2 Firmware Patcher
=====================

Unofficial software — not supported by Tasty Chips

This software is an independent community project. It is not affiliated with,
endorsed by, or supported by Tasty Chips. For installation help, bug reports,
and support, please contact this project’s maintainers rather than Tasty Chips.
Use it at your own risk.

Guided setup
------------

Download the setup archive for your desktop from
https://github.com/patois/gr2-firmware-patcher/releases/tag/v0.1.0-beta.1

Extract the archive for your computer and open GR-2 Firmware Patcher Setup.
Your browser will open a local guide. Choose a parent folder on your
computer. Setup verifies and extracts the tool into a new gr2-firmware-
patcher folder. Open its README.txt for usage. Running the patcher still
requires Python 3.11+ on Linux or macOS and your own supported firmware.
Setup never patches or flashes firmware.

macOS builds are ad hoc signed and Windows builds are unsigned. If your
system blocks setup, use the manual instructions below.
The release includes setup source and SHA-256 checksums.

Host requirements for building
------------------------------

- Linux or macOS with Python 3.11+ (standard library only), Bash available
  on PATH, and normal Unix process/signal support for the supervision tests.
  An ARM64 host, compiler, cross compiler, Docker and pip packages are not
  needed: the vendor engine is preserved rather than recompiled.

- An original GR-2 firmware update obtained separately from Tasty Chips,
  in the supported ZIP, .tgz or .tar layout described below. Keep the original
  input unchanged; the patcher writes a separate modified update.

- A writable output directory and temporary-file storage, with enough disk
  and memory for compressed and unpacked copies of the input. Archive checking
  and repacking read firmware data into memory; requirements scale with input
  size. Root access and a connected instrument are not needed to patch.

- No network access is required after obtaining the source and firmware input.
  Run the Python checks below before using a generated update.

This project owns firmware inspection, update repacking, the small persistent
boot hook, and supervision of an optional external launcher. The graphical
launcher is the separate gr2-launcher project; its source and runtime are not
bundled into firmware updates by this project.

Optional USB audio receive-stall workaround
-----------------------------------------
USB_AUDIO_FIX.md documents the measured driver failure, the narrowly scoped
Python runtime workaround in tools/usb_audio_fix.py, its validation and its
installer/removal commands. This optional maintenance component resides in
writable launcher storage; it does not modify stock OS or firmware files.
It is not automatically included in patched firmware updates.

Responsibilities
----------------
- Identify plausible GR-2 updates using model/layout heuristics, without
  version allowlists or reference-hash acceptance checks.
- Preserve the vendor engine, boot configuration and engine restart behavior.
- Inject a small hook before runrs's engine restart loop.
- Discover an optional launcher on mounted USB storage or /media/internal.
- Handle missing/broken launcher startup and continue into the stock engine.
- Verify rebuilt archives and test selection, failure and timeout behavior.

The cross-project boundary is specified in LAUNCHER_INTERFACE.txt. Firmware
compatibility heuristics and the launcher interface revision are independent:
an interface revision does not impose a GR-2 firmware version requirement.

Current implementation
----------------------
The read-only checker, boot-hook supervisor and verified update repacker are
implemented. The graphical launcher is implemented in the separate gr2-launcher
project. Original vendor archives and the extracted firmware tree are never
overwritten.

How it works and boot order
---------------------------
On your computer, patch_firmware.py checks the original update's model and
startup layout, inserts a call into runrs just before its engine restart loop,
and adds boot/gr2-boot-hook.py to the update as
config/usr/local/libexec/gr2-boot-hook.py. It then repacks and verifies a new
update ZIP. It does not install the update or connect to the GR-2; install the
generated ZIP through the instrument's normal firmware-update procedure.

Once installed, the effect is a persistent opportunity to run an external
launcher before the original synth starts. The vendor synth executable,
systemd service, boot configuration and engine restart logic are preserved.
The patch does not embed a launcher or applications, or change hardware/audio
settings itself. The external launcher supplies its own menu and applications;
you can replace its files without rebuilding the firmware.

The startup chain is:

  rs.service
    -> /bin/bash /home/gr2/runrs (vendor startup script)
    -> /usr/bin/python3 -I /usr/local/libexec/gr2-boot-hook.py
    -> /bin/bash <selected storage>/gr2-launcher/launch.sh (if found)
    -> back to runrs, then /home/gr2/ursengine (original synth)

The hook runs once per runrs invocation, before the restart loop. A healthy
launcher can remain running with its applications; the stock synth starts
after that launcher session ends. Subsequent stock-engine restarts stay in
the vendor loop and do not reopen the launcher.

Selection and execution follow this order:

1. If a prepared firmware update exists at the internal data root
   (/media/internal/latest_gr2_fw.zip or gr2_fw_*.zip/.tce), skip custom startup
   and continue to the stock engine so its updater can proceed.
2. Look for gr2-launcher/launch.sh at the root of genuinely mounted USB storage
   under /media, allowing up to two seconds for discovery. A
   gr2-launcher/disabled marker on any discovered USB drive bypasses all
   launchers, including the internal one. Otherwise, select the first available
   USB launcher in lexical mount-path order. Drives without either file are
   ignored; this hook does not mount drives itself.
3. If no USB launcher was found by the deadline, try
   /media/internal/gr2-launcher/launch.sh on the mounted internal data storage.
   /media/internal/gr2-launcher/disabled bypasses this internal launcher.
4. If neither location supplies a launcher, continue to the original synth.

Only one launch.sh is executed. A failing USB launcher goes directly to stock;
it does not fall back to the internal launcher. The hook runs launch.sh in its
own directory as a supervised child, rather than sourcing it into runrs.
It requires readiness within 15 seconds and ongoing health messages within
each 10-second window. Exit, startup failure or a health/protocol failure
triggers session-process cleanup and return to stock. Missing Python or a
missing hook also lets runrs continue to stock. A service-stop signal instead
stops startup without launching the synth. See LAUNCHER_INTERFACE.txt for the
complete launcher contract and recovery details.

Inspect an update:
  python3 check_firmware.py gr2_fw_1.9.0-e2edb3df.zip

Both commands (check_firmware.py and patch_firmware.py) report changes in
the original input relative to the 1.8.4 file hashes in baseline.json.
Use --compare with either command to select another original archive.

  python3 check_firmware.py gr2_fw_1.9.0-e2edb3df.zip --compare gr2_fw_1.8.4-b214c0dd.zip

The comparison lists added, removed and modified regular files. It highlights
startup, services, audio/USB, boot and engine paths by name. Groups may
overlap or miss unfamiliar filenames, so review the full changes list.
This compares file contents only. Patch verification separately checks
preservation of vendor metadata. Differences never determine compatibility.
An explicitly supplied reference must pass the same inspection as the input.

Run checks:
  python3 -m unittest -v test_check_firmware test_boot_hook test_patch_firmware

Build a modified update (runs the local checks before publishing):
  python3 patch_firmware.py gr2_fw_1.9.0-e2edb3df.zip --output-dir dist

Generic use with another release:
  python3 patch_firmware.py /path/to/gr2_fw_VERSION-SUFFIX.zip --output-dir /path/to/output

Inputs may be the vendor ZIP, its .tgz payload, or an uncompressed .tar,
retaining the original gr2_fw_<major>.<minor>.<patch>-... filename. Output is
always a new ZIP plus its JSON verification report. The tool works from any
working directory and does not connect to the instrument.

There is no firmware-version allowlist and no engine/script hash allowlist.
The engine only needs to match the ARM64 ELF heuristic; the primary gadget
script and startup files must match the documented GR-2 model/layout checks.
The expected restart-loop anchor must be unique. Unsupported layouts, unsafe
archive members, existing hook injections, or preservation-check failures
cause refusal rather than a guessed patch.

The core tests generate a minimal synthetic update and exercise a future
release with different engine and startup content. No vendor files are
required. Place original 1.8.2, 1.8.3, 1.8.4 or 1.9.0 ZIPs beside the scripts
to include those releases independently in inspection and repacking tests.
The fixture names in firmware_fixtures.py only select optional tests.

Host validation of the 1.9.0 ZIP from the Tasty Chips GR-2 support page
(SHA-256 53ba6b421ce13fe23dfffac5db5cbb654c72a272d3a1e3fab4b9fcfd66de962b)
found only ursengine changed from 1.8.4. Repacking preserved the engine and
all other untouched files.

On 2026-12-21 the owner confirmed installation of gr2_fw_1.9.0-d6fc52dc.zip
and launcher operation on the physical GR-2. The installed ursengine, runrs
and boot hook matched the build by SHA-256. The boot journal showed launcher
readiness followed by startup of the stock 1.9.0 engine. This check covered
startup and handoff only. Audio and individual apps were not retested.

The output name retains the source firmware version and gets a new hexadecimal
suffix derived from the payload. This is a naming convention, not a version
compatibility gate. The ZIP contains one correspondingly named .tgz, matching
the vendor updater layout. A .report.json records the verification and tests.
Existing output files are refused; build in another output directory to repeat.

Only runrs changes among vendor files. The update adds the standalone Python
supervisor under config/usr/local/libexec and necessary parent directories.
All other member contents, owners, permissions and timestamps are compared
against the source archive, including the packed engine and boot configuration.

Without an external launcher, the hook proceeds to stock after its bounded
USB discovery window. It does not install a placeholder menu. Put a compatible
launcher at /media/internal/gr2-launcher/launch.sh or the root of a mounted USB
drive under gr2-launcher/launch.sh. See LAUNCHER_INTERFACE.txt for readiness,
health and app-exit requirements before writing that entry point.

Diagnostics use the rs.service journal (journalctl -u rs.service).
Recovery: put an empty disabled file in the gr2-launcher directory of a USB
drive mounted during discovery, or the internal launcher directory. A USB
disabled marker overrides an internal launcher too.

Physical validation: the owner installed the modified update and confirmed
that the launcher persists across power cycles. The separate launcher project
records physical control, application-return and shared-volume checks. Archive
and process tests are still required for every newly modified update; prior
hardware acceptance does not guarantee compatibility with a future layout.

IDA findings and their limitations are in analysis/update-process.txt.
The GR-MEGA comparison is out of scope for GR-2 implementation.

Source-only distribution and required inputs
-------------------------------------------
This repository ships the patcher, boot hook, tests and documentation only.
You must obtain an original GR-2 firmware update from Tasty Chips yourself and
pass its archive path to patch_firmware.py. No firmware, vendor engine or
modified update is distributed here. Modified updates and verification reports
are generated locally. Optional tests using real updates skip when those input
archives are absent; synthetic and boot-hook tests remain available.
