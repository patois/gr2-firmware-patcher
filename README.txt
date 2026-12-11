GR-2 firmware patcher and boot hook
==================================

Unofficial software — not supported by Tasty Chips

This software is an independent community project. It is not affiliated with,
endorsed by, or supported by Tasty Chips. For installation help, bug reports,
and support, please contact this project’s maintainers rather than Tasty Chips.
Use it at your own risk.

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

Inspect an update:
  python3 check_firmware.py gr2_fw_1.8.4-b214c0dd.zip

Run checks:
  python3 -m unittest -v test_check_firmware test_boot_hook test_patch_firmware

Build a modified update (runs the local checks before publishing):
  python3 patch_firmware.py gr2_fw_1.8.4-b214c0dd.zip --output-dir dist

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

Tests cover the supplied 1.8.2/1.8.3/1.8.4 archives plus a synthetic unfamiliar
release with a different version, engine hash and startup-script hash. This
proves that acceptance is not tied to those reference releases; it does not
promise compatibility with arbitrary future boot-script redesigns.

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
