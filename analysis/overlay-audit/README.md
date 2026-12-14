# GR-2 overlay filesystem change audit

Inspection date: 2026-12-14. Evidence: the supplied SD-card image and read-only
inspection of the physical GR-2 through its configured SSH alias.

The current root overlay is **RAM-backed**. The SD-card image contains its
persistent lower filesystem, but cannot preserve a previous boot's RAM upper
layer. This audit therefore compares three distinct states:

1. The image's root filesystem.
2. The physical unit's persistent, read-only lower root.
3. The physical unit's current RAM upper layer, compared against that lower root.

Within the scope defined below, the upper layer contains **223 entries**:
12 files with changed bytes, 116 entries with unchanged data/target/type/mode/owner,
81 copied-up directories, and 14 added directories. The lower root has
**9 changed files, 3 removed entries, 2 additional directory link-count changes,
and 47 further entries with timestamp-only differences** from the image.
These are observed differences; they do not establish who made them.

## Evidence and preservation

Source: `/Users/dennis/Downloads/gr2-sd.img.zst`.

SHA-256:

```text
fb2571968c498b4b5d7e8ee008b65d436edb6dde471ba3d398f12929e00303fa
```

This matches the supplied `.sha256` sidecar. Full stream decompression also
completed successfully, including Zstandard's stream checksum. The decompressed
image length is 62,570,627,072 bytes. Inspection used a separately written,
chunk-compressed analysis copy and a userspace ext4 reader; the image was never
mounted or opened for writing. No device file, stock filesystem or application
data was explicitly written, remounted, repaired or deleted. No application was
stopped, started or installed.

Physical reads used privileged file access where needed, `lstat`, `readlink`,
extended-attribute reads, and SHA-256 over regular files opened with
`O_RDONLY | O_NOATIME | O_NOFOLLOW`. SSH authentication and ordinary background
services can themselves update live session records and logs. Directory reads
can update access times. Consequently this is a live inspection, not a frozen
forensic acquisition or a claim that every byte of RAM stayed unchanged.

The device reported `2026-08-13T13:31:47Z` at the start of the main inventory,
although the host inspection date is 2026-12-14. Device timestamps are evidence
values, not trustworthy dates of operator actions. The image's filesystem and
file timestamps also cannot establish the date of every modification.

## Filesystem layout

The image has a DOS/MBR partition table with 512-byte sectors:

| Partition | Start byte | Length in bytes | Role |
| --- | ---: | ---: | --- |
| 1 | 8,388,608 | 536,870,912 | FAT boot filesystem; payload contents excluded |
| 2 | 545,259,520 | 2,179,690,496 | ext4 lower root, label `rootfs` |
| 3 | 4,186,017,792 | 58,382,512,128 | Btrfs application/data storage |

The image's boot command line selects `overlayroot=tmpfs:recurse=0`. Only that
overlay-selection setting was used as boot evidence for this report.
The physical mount table independently confirms:

| Mount | Source/type | Relevant state |
| --- | --- | --- |
| `/media/root-ro` | `/dev/mmcblk0p2`, ext4 | `ro` |
| `/media/root-rw` | `tmpfs-root`, tmpfs | RAM backing store |
| `/` | `overlayroot`, overlay | `lowerdir=/media/root-ro`, `upperdir=/media/root-rw/overlay`, `workdir=/media/root-rw/overlay-workdir/_` |
| `/boot/firmware` | `/dev/mmcblk0p1`, vfat | `ro` |
| `/media/internal` | `/dev/mmcblk0p3`, Btrfs | Separate writable application/data mount |

Captured overlay origin handles reference the image's lower-root filesystem
UUID. Mount state was checked
again after collection: lower root and boot were still read-only.
Changes below the separate data mount are not root-upper changes. The Btrfs
superblock was identified, but application/data contents were not audited.

## Current upper-layer changes

The complete per-entry list is [upper-entries.tsv](upper-entries.tsv).
Paths in that list are paths in the merged root; prepend
`/media/root-rw/overlay` to locate the actual upper object.

### Files with changed bytes

| Path | Observed difference from physical lower root | Interpretation and limits |
| --- | --- | --- |
| `/etc/fstab` | Original four-line table replaced by overlayroot's generated table; original root entry disabled, overlay root entry added, lower root referenced read-only; internal Btrfs mount retained | Normal overlayroot boot setup. Persistent lower `fstab` is byte-identical to the image. |
| `/etc/NetworkManager/system-connections/usb-gadget.nmconnection` | Connection UUID differs; all other lines agree | Profile identity regenerated/replaced; no functional network-setting change is demonstrated. |
| `/root/.cache/mesa_shader_cache_db/index` | SHA-256 differs | Graphics shader-cache activity. |
| `/root/.cache/mesa_shader_cache_db/part0/mesa_cache.db` | SHA-256 differs | Graphics shader-cache activity. |
| `/root/.cache/mesa_shader_cache_db/part0/mesa_cache.idx` | SHA-256 differs | Graphics shader-cache activity. |
| `/var/cache/samba/browse.dat` | SHA-256 differs | Samba browse state; contents were not reproduced. |
| `/var/lib/NetworkManager/dnsmasq-usb0.leases` | SHA-256 differs | DHCP lease state; client details were not reproduced. |
| `/var/lib/NetworkManager/timestamps` | Profile UUID keys and recorded values differ | Network activation bookkeeping. |
| `/var/lib/systemd/random-seed` | SHA-256 differs | Runtime random-seed state; seed contents were not reproduced. |
| `/var/log/samba/log.nmbd` | SHA-256 differs | Service log activity; no actor attribution. |
| `/var/log/samba/log.smbd` | SHA-256 differs | Service log activity; no actor attribution. |
| `/var/log/wtmp` | SHA-256 differs | Session accounting, potentially including this inspection's SSH login. |

The current saved ALSA mixer state has **no upper-layer replacement** in this
inventory. Its persistent difference is documented separately below.

### Copied-up objects and added directories

Copy-up alone does not demonstrate a changed setting or an edited file.

- Mesa's cache subtree accounts for 152 upper objects: 51 directories and
  101 regular files. Only the three files named above differ in bytes. The
  other 98 files agree with the lower files, including the small per-part
  cache files under `part1` through `part49`.
- `/usr/lib/aarch64-linux-gnu/libSDL2-2.0.so.0` exists as an upper symlink but
  still targets `/usr/local/lib/libSDL2-2.0.so.0`, exactly as in the lower root
  and image. Its existence in the upper layer is not evidence of a changed
  SDL library. No in-scope persistent library-byte difference was found.
- `/etc/.pwd.lock`, `/etc/machine-id`, the apt/dpkg lock files, Samba databases,
  NetworkManager's empty `seen-bssids`, and the systemd timer/time-sync marker
  files have unchanged bytes, types, permissions and owners versus the lower
  files. Their individual timestamp differences are recorded in the ledger.
  Samba credential/database contents and machine identity values are omitted.
- `/tmp/blinkpipe` and `/tmp/grui_pipe` are FIFOs with the same type,
  permissions and owners as their lower counterparts. No FIFO was opened or
  consumed; pipe traffic is not part of this audit.
- Two added empty directories are `/media/root-ro` and `/media/root-rw`,
  overlayroot's mountpoint placeholders.
- Twelve added directories are three service-private directory trees beneath
  each of `/tmp` and `/var/tmp`, each with a nested `tmp`: ModemManager,
  systemd-logind and systemd-timesyncd. The ledger substitutes `<boot-id>` and
  `<suffix>` for ephemeral identifiers, retaining one row per actual entry.

All 14 added in-scope objects are directories. No added regular application
file, changed permission/owner, or changed regular-file hard-link count was
found in the in-scope upper entries. Directory link counts naturally differ
between a partial tmpfs upper tree and a complete ext4 lower tree; the ledger
records both without treating those differences as file deletions.

### Overlay metadata and hiding semantics

Four upper directories have `trusted.overlay.opaque=y`:

```text
/tmp/.ICE-unix
/tmp/.X11-unix
/tmp/.XIM-unix
/tmp/.font-unix
```

Each hides any lower children of that directory. The captured lower inventory
contains no children beneath these four paths, so they hide no additional
in-scope lower entries in this comparison. They must still be treated as
opaque, rather than ordinary merged directories.

No in-scope whiteout was found. No redirect or metacopy attribute was found in
the captured upper entries. `trusted.overlay.origin` appears on 198 in-scope
entries and `trusted.overlay.impure` on 72; these are overlay bookkeeping,
not file-content changes. Their attribute names are recorded in the ledger;
internal handles are omitted. Existing journal ACLs and the random-seed
creditability attribute are also recorded by name.

The upper tree's root directory itself is owned by `0:0`, mode `0755`, with
link count 8 and `trusted.overlay.uuid`/`trusted.overlay.impure` attributes.
It is not opaque. It is additional to the 223 descendant entries in the
ledger. The image and physical lower root directories both have mode `0755`,
owner `0:0`, link count 18 and no extended attributes.

## Persistent lower-root differences from the SD-card copy

These differences exist underneath the current RAM overlay. They establish
that persistent state differs from the supplied image; they do not establish
whether an earlier overlay, an update, offline maintenance, or normal state
saving produced them. No writable remount was performed during this audit.

All entries are listed in [lower-changes.tsv](lower-changes.tsv).

| Path | Difference |
| --- | --- |
| `/etc/NetworkManager/system-connections/usb-gadget.nmconnection` | Only the connection UUID differs from the image; the current upper file uses a third UUID. UUID values are omitted. |
| `/etc/fake-hwclock.data` | Saved value changes from `2026-08-13 13:18:13` to `2026-08-13 13:18:51`. This is a stored clock value, not a reliable modification date. |
| `/root/.cache/mesa_shader_cache_db/part0/mesa_cache.idx` | File bytes differ. |
| `/var/lib/NetworkManager/timestamps` | Two profile keys and their timestamp values differ. |
| `/var/lib/alsa/asound.state` | Saved `Master Playback Volume` left/right values change from `112/112` to `101/101`; associated stored dB values change from `-1000/-1000` to `-2100/-2100` (hundredths of a dB). All other text agrees. This does not measure current audible output or physical knob positions. |
| `/var/lib/systemd/random-seed` | File bytes differ. |
| `/var/log/samba/log.nmbd` | File bytes differ. |
| `/var/log/samba/log.smbd` | File bytes differ. |
| `/var/log/wtmp` | File bytes differ. |
| `/media/UBUNTU 26_0` | Empty removable-media mountpoint directory is absent. |
| `/media/UBUNTU 26_0/.udevil-mount-point` | Associated marker file is absent. |
| `/tmp/bla.txt` | File is absent. Its name alone does not establish purpose or author. |
| `/media` | Directory link count changes from 5 to 4, consistent with the missing child directory; timestamps also differ. |
| `/usr/local` | Directory link count changes from 10 to 11; timestamps also differ. Firmware-related descendants are outside this report's scope. |

An additional **47 entries have different mtime and/or ctime but unchanged
content, symlink target, type, permissions, owner and link count**. Each is
listed in [lower-timestamp-only.tsv](lower-timestamp-only.tsv), with raw Unix
nanosecond values for both states. These include USB/network configuration,
udev rules, gadget setup scripts, boot-display setup, the SDL symlink, temporary
directories/FIFOs, NetworkManager state and saved backlight state. A timestamp
change may indicate copying, replacement, touching, or metadata maintenance;
it does not prove a semantic edit.

The image reader exposes on-disk ext4 ACL encoding while Linux exposes the
expanded userspace ACL encoding. The journal-directory ACLs are semantically
equal after normalization, rather than an ACL change. No other extended-
attribute difference was found among the compared in-scope lower entries.
No in-scope file type, permission or owner difference was found. Regular-file
link counts agree. **28,063 in-scope regular files have identical SHA-256
values** between the image and physical lower root.

The package status database is unchanged from the image and has no captured
upper replacement. Copied-up apt/dpkg locks and an apt timer stamp do not
establish that packages were installed, upgraded or removed.

## Coverage, method and limits

The image inventory read 43,973 entries; the physical lower inventory read
43,975 and the upper inventory 224, with no reported traversal, attribute or
hashing errors. These raw counts already exclude engine-name matches and boot
payload descendants. Further scope filtering produces **38,497 image entries,
38,494 lower entries and 223 upper entries** used in the ledgers. Root
directories themselves are described separately.

Excluded from the report: ursengine/rsengine payloads and internals, their
startup service/runner and firmware boot-hook integration, staged firmware
under `/tmp/fw`, boot payloads, kernel module/firmware/source trees, and
application/data contents on separate mounts. A container directory's metadata
may still be listed without analyzing its excluded descendants. No excluded
payload contents or binary analysis are included.

Method:

1. Verify the source SHA-256 against its sidecar; decompress the full stream
   into a separate chunk-compressed cache for bounded random reads.
2. Decode MBR offsets and read ext4 using `dissect.extfs` in userspace.
   Walk entries without following symlinks. Hash regular-file contents;
   collect type, permissions, ownership, link target, timestamps, link count
   and extended attributes. Read the boot overlay-selection argument only
   as supporting filesystem-layout evidence.
3. Read the physical mount table, lower tree and upper tree. Do not follow
   symlinks, open FIFOs/devices, remount filesystems, or replay a journal.
   Collect whiteout device numbers and overlay extended attributes as well
   as ordinary metadata and regular-file hashes.
4. Compare image against lower for persistent differences, then upper against
   lower for current copy-ups and changes. Normalize ACL representation.
   Interpret opaque directories before checking hidden lower descendants.
5. Check selected text-file diffs, independently read link counts and root
   metadata, and recheck read-only mount flags. Produce sanitized ledgers;
   retain raw acquisition data separately from project source.

Comparison is path-based and records observable state, not an operation log.
A byte-identical replacement may leave only timestamps or an upper object.
A file changed and later restored may leave no evidence. Changes in previous
RAM upper layers are lost after reboot unless independently saved. The SD-card
copy cannot recover them. Deleted-file carving, journal archaeology, storage
allocation/inode-flag changes and excluded application/firmware contents were
not investigated. Hashing and metadata collection were sequential while
services continued running; volatile files can change between reads.
The report supports a complete list of captured in-scope upper objects and
observed lower differences, not an exhaustive history of every past action.

The TSV ledgers omit raw file contents, network/credential values, random-seed
bytes and internal overlay handles. `same data/target/type/mode/owner` means
those properties compare equal; timestamps or overlay bookkeeping can still
differ. Directory sizes are shown as `-` because tmpfs and ext4 directory
allocation sizes are not meaningful content comparisons.

Validation: ledger row counts and classifications were checked against the
acquired inventories; selected text-file hashes matched the main inventory;
ACL normalization, opaque-directory handling, permission/owner comparisons
and scope exclusions passed. The source SHA-256 was recomputed at the end
and was unchanged.
