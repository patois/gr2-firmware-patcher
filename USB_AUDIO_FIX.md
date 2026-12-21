# USB audio receive stall: runtime workaround

Status, 2026-12-21: root cause reproduced on the physical GR-2; runtime
workaround implemented, installed and checked as described below. This
maintenance component is separate from firmware repacking.

## Cause and evidence

The affected DWC2 driver masks the ISO OUT token recovery interrupt after
initial synchronization. A late/missed completion can leave the audio receive
endpoint disabled, with requests queued and no interrupt available to restart
it. ALSA still reports RUNNING, no available frames and no input error or xrun.
Networking and other audio paths can keep running.

The measured combination is the BCM2711 controller, hardware ID `0x4f54280a`,
kernel `6.6.78-v8-fastgoodix+`, DWC2 source version
`567FA602C2C8FC44C206DD4`, with buffer DMA rather than descriptor DMA.
Direct IDA MCP inspection of that module identified the synchronization-mask
policy. No recovered vendor code or driver binary is distributed here.

Physical measurements on 2026-12-15:

- Delaying completion delivery by 6 ms reproduced a persistent receive stall.
  The hardware and application frame counts stopped together, with two pending
  requests and a disabled endpoint. Other application activity continued.
- Enabling `DOEPMSK.OUTTKNEPDIS` (`0x0f` to `0x1f`) resumed reception without a
  reconnect, PCM reopen, application restart or history clear: 95,664 frames
  arrived over the next two seconds.
- A separate natural stall occurred about 370 seconds into trace observation.
  The final receive completion was followed by an empty `-ENODATA` completion;
  feedback completions continued. The receive pointer stopped at 44,741,952.
  The workaround resumed that same PCM immediately after installation.
- With the workaround running, twenty 4/6/12/24 ms delayed-completion trials
  recovered automatically. The slowest observed recovery after restoring
  completion delivery was 53.54 ms, with no added playback underruns.
- A physical startup fixture verified that the wrapper retains the launcher's
  PID, inherited boot-status pipe and exit code, and that the worker does not
  keep the status pipe open after launcher exit. This is not a full reboot test.
- Receive/output assertions held throughout a subsequent 600-second loop:
  the same capture PCM, no receive stall and no added output underrun. Its
  final aggregate byte-for-byte file-preservation assertion failed; the
  application's preferences were observed autosaving as FILE playback
  advanced. This overall harness is not recorded as an all-checks pass.
  A corrected separate 60-second comparison preserved non-playlist settings,
  both saved recording hashes and launcher metadata, while allowing playlist
  cursor fields to autosave normally. No old preference snapshot was restored.
- After stopping and restarting the host test stream, the same PCM received
  12,000 frames in a quarter second. The test generator was then stopped and
  the isolated tracing instance removed. The recovery worker remains active.
- All 54 source tests passed, including mask safety, unknown-device exclusions,
  installer round-trip/idempotence, boot supervision, status-FD preservation
  and normal launcher execution when worker creation fails.

These observations establish the receive latch-up mechanism. They do not
identify every source of initial USB packet delay or recover already-lost
samples. No claim of artifact-free listening or unlimited endurance is made.

## Scope and safeguards

`tools/usb_audio_fix.py` enables the recovery interrupt only for that measured
kernel/module/controller combination, active ISO OUT with queued requests,
and the expected register-mask value. Unknown configurations are untouched.
It checks every 50 ms, so the driver may briefly mask recovery again during a
host stream transition before the helper restores it. Empty endpoints are
excluded to avoid an OUT-token interrupt storm. No PCM, endpoint-control, DMA,
transfer-completion or USB-reset registers are written.

This is a narrow userspace workaround using `/dev/mem`, not a replacement
driver. It rechecks the mask before its aligned write but cannot acquire the
kernel driver's spinlock. A vendor driver fix under that lock remains the
preferred long-term solution. Descriptor-DMA issues, cable removal, host
playback stopping and other kernel versions are outside this workaround.

The helper changes no stock OS file, module, boot archive, gadget descriptor,
sample format or channel layout. It never reconnects USB. Everything installed
by its installer resides in writable launcher application storage.

## Installation and removal

Python 3 and its standard library are the only dependencies. No build,
download, package installation or prebuilt binary is required. Review the
version-specific scope above and run the checks before copying both source
scripts together to the instrument's writable application storage:

```sh
python3 -m unittest test_usb_audio_fix -v
sudo python3 tools/install_usb_audio_fix.py /media/internal/gr2-launcher
```

The installer recognizes the launcher's normal `launch.sh` entry, atomically
installs the helper and changes that entry to exec the original launcher through
the helper. It preserves permissions and is idempotent. Unrecognized launcher
entries and symlinks are refused. It does not update firmware or modify the
launcher source tree. Reinstall this optional integration after a launcher
update that replaces `launch.sh`.

For persistent recovery across app launches, update both the helper and the
launcher. Check for gr2launcher/usb_recovery.py before reinstalling the wrapper.
The earlier launcher signals every other process in its group at menu exit.
This also terminates the legacy forked worker when selecting an app. The
legacy startup path remains available for older installations but cannot
guarantee protection inside apps.

On supported hardware the wrapper sets GR2_USB_RECOVERY=1 for the supervisor
and execs the launcher with its original PID, arguments and boot status pipe.
The supervisor consumes the flag before spawning children and starts one
worker with --until-pid. The worker stays in the launcher process group with
no boot status descriptor. Menu and app cleanup exempt only this live child.
The supervisor reaps and retries failed workers in both loops with delays
from 1 to 30 seconds. Shutdown stops the worker before final group cleanup.
Check, list, preview and UI-only commands do not start a worker.

For an already-running launcher, a foreground live-session worker can be run
with `--until-pid LAUNCHER_PID`; it exits when that specific process exits.
This does not require restarting a running application. A file lock excludes
duplicate workers and allows a brief lock handoff when a launcher exits.

Remove the startup integration with:

```sh
sudo python3 tools/install_usb_audio_fix.py --remove /media/internal/gr2-launcher
```

Stop any current live-session worker separately, or exit the launcher. Removing
the wrapper restores its original entry exactly; the inactive helper source
may remain in application storage. An already-enabled recovery bit is left
alone until the driver reinitializes it; removal does not reset or reconnect
USB merely to restore a register. Saved audio and application preferences are
never touched by installation/removal.


## Physical receive recovery follow-up — 2026-12-17

A running launcher session had no recovery worker despite the normal startup
wrapper still being installed. Deck 1 selected LIVE USB correctly, but ALSA
reported RUNNING with both receive pointers at zero and queued USB requests.
The measured kernel/module combination remained supported and DOEPMSK was
0x0f. Starting the installed helper for that launcher's lifetime enabled 0x1f,
but this instance still received zero frames during a known active Mac producer.
The helper alone must not be described as recovering every stalled state.

A controlled volatile USB-C gadget unbind/rebind, with the helper active,
restored reception without restarting Cutglass or clearing its history. Capture
recorded one recovery, no capture xrun, and progressed from 90,528 to 764,688
frames across seven two-second sample intervals. Main and USB-A cue added zero
xruns. Both Mac default audio-output selections were preserved by device UID.
Two further producer stop/start trials each advanced about 144,800 frames over
three-second samples with the same capture session and no added recovery/xrun.
The test producer was stopped afterward; an idle host then correctly leaves
input waiting until another producer sends audio. Deck transport, mix, saved
data, OS/driver files and gadget descriptors were not changed. The live-session
worker remains tied to the existing launcher; normal startup integration is
still present. This finite recovery does not establish sustained receiver
reliability, identify why the initial state persisted, or add an automatic
USB-reconnect policy to the helper.

Physical test on 2026-12-21 with GR-2 firmware 1.9.0
--------------------------------------------------
The USB capture pointer stopped at 5,347,968 with two queued requests and
the endpoint disabled. Starting the live-session helper restored the same PCM
to 5,437,056 frames after two seconds. With the updated launcher and helper,
a forced worker exit during Cutglass capture caused a replacement to take
the lock without a PCM restart. The replacement survived return to the menu
and reopening Cutglass. The register mask returned to 0x1f on the new stream.
This checks launcher lifecycle and reception. It cannot establish that every
host disconnect or future receive stall will recover.

During two 88-second observation windows after reopening, the USB hardware
pointer advanced at every half-second sample, reaching 9,239,568 frames.
Deck 2 reported held motion in both directions and resumed forward playback.
Cutglass reported zero capture stalls and zero xruns. Both saved deck WAV
checksums matched their pre-install values. These measurements do not
establish audible quality or indefinite operation.
