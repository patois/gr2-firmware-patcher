#!/usr/bin/env python3
"""Narrow runtime workaround for the identified GR-2 DWC2 ISO OUT stall.

No OS files, module images, gadget configuration or PCM handles are changed.
The affected driver masks OUTTKNEPDIS after initial synchronization, but the
buffer-DMA endpoint can need that interrupt again after a missed completion.
Only the measured kernel/module/controller combination is supported.
"""
import argparse
import ctypes
import fcntl
import mmap
import os
from pathlib import Path
import re
import select
import signal
import struct
import sys
import threading

KERNEL = '6.6.78-v8-fastgoodix+'
MODULE = '567FA602C2C8FC44C206DD4'
BASE = 0xfe980000
SIZE = 4096
MASK = 0x814
OUT_TOKEN = 0x10
DEBUG = Path('/sys/kernel/debug/usb/fe980000.usb')


def affected():
    try:
        return (os.uname().release == KERNEL
                and Path('/sys/module/dwc2/srcversion').read_text().strip() == MODULE
                and b'brcm,bcm2711' in Path('/proc/device-tree/compatible').read_bytes()
                and re.search(r'^dma_desc_enable\s*:\s*0\s*$',
                              (DEBUG/'params').read_text(), re.M))
    except OSError:
        return False


def maintain(registers, endpoint_text):
    """Set only the recovery mask, with queued, active buffer-DMA ISO OUT.

    This is a userspace workaround, not a replacement for a driver fix under
    its spinlock. Recheck the mask before the aligned write; refuse unfamiliar
    masks. No endpoint, DMA, transfer-completion or USB reset register is written.
    """
    get = lambda off: struct.unpack_from('<I', registers, off)[0]
    if get(0x40) != 0x4f54280a or get(MASK) != 0x0f:
        return False
    enabled = get(0x81c) >> 16
    for ep in range(1, 8):
        ctl = get(0xb00+ep*32)
        if not (enabled & (1 << ep) and ctl & 0x8000
                and (ctl >> 18) & 3 == 1):
            continue
        # Empty endpoints must not generate an OUT-token interrupt storm.
        try:
            queued = re.search(r'^\s*\*?\s*req .* bytes @', endpoint_text(ep), re.M)
        except OSError:
            continue
        if queued and get(MASK) == 0x0f:
            struct.pack_into('<I', registers, MASK, 0x1f)
            get(MASK)  # Complete the posted MMIO write before unmapping.
            return True
    return False


def watch(stop, parent=None, until_fd=None):
    if not affected():
        return
    # All instances use the installed source directory; the lock contains no
    # owner data. Parent/boot process-group lifetime also covers this worker.
    with Path(__file__).with_suffix('.lock').open('a') as lock:
        # A previous launcher's live-session worker may need one polling tick
        # to release its lock. This wait never delays the launcher process.
        for _ in range(20):
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                if stop.wait(.05):
                    return
        else:
            return
        fd = os.open('/dev/mem', os.O_RDWR | os.O_SYNC)
        try:
            with mmap.mmap(fd, SIZE, flags=mmap.MAP_SHARED,
                           prot=mmap.PROT_READ | mmap.PROT_WRITE, offset=BASE) as regs:
                while not stop.is_set() and (parent is None or os.getppid() == parent):
                    if until_fd is not None and select.select([until_fd], [], [], 0)[0]:
                        break
                    if not affected():
                        break
                    if maintain(regs, lambda ep: (DEBUG/f'ep{ep}out').read_text()):
                        print('gr2-usb-audio: enabled ISO OUT recovery interrupt',
                              file=sys.stderr, flush=True)
                    stop.wait(.05)
        finally:
            os.close(fd)


def run_worker(parent, until_fd=None):
    stop = threading.Event()
    for sig in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
        signal.signal(sig, lambda *_: stop.set())
    if parent is not None:
        # Exit if the launcher dies; check again after prctl closes the fork race.
        libc = ctypes.CDLL(None, use_errno=True)
        if libc.prctl(1, signal.SIGTERM, 0, 0, 0) != 0 or os.getppid() != parent:
            return
    try:
        watch(stop, parent, until_fd)
    except (OSError, ValueError) as error:
        print('gr2-usb-audio: inactive: '+str(error), file=sys.stderr, flush=True)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--launcher', type=Path)
    p.add_argument('--until-pid', type=int,
                   help='temporary live-session worker; exit when this PID exits')
    args, rest = p.parse_known_args()
    if args.launcher:
        entry = args.launcher.resolve()
        if not entry.is_file():
            p.error('launcher entry is missing')
        os.environ.pop("GR2_USB_RECOVERY", None)
        if not any(arg in ('--check', '--list', '--preview', '--demo-app', '--ui-fd')
                   for arg in rest) and affected():
            # New launchers supervise the worker across menu and app cleanup.
            # Older launchers still need the original fork/exec protocol.
            if (entry.parent/'gr2launcher/usb_recovery.py').is_file():
                os.environ['GR2_USB_RECOVERY'] = '1'
                return os.execv(sys.executable, [sys.executable, '-I', str(entry), *rest])
            parent = os.getpid()
            try:
                pid = os.fork()
            except OSError as error:
                print('gr2-usb-audio: worker unavailable: '+str(error),
                      file=sys.stderr, flush=True)
                pid = None
            if pid == 0:
                # Do not keep the boot-status pipe alive after the launcher dies.
                os.closerange(3, 65536)
                run_worker(parent)
                os._exit(0)
        # exec retains the launcher's PID, process group, signals and status FD.
        os.execv(sys.executable, [sys.executable, '-I', str(entry), *rest])
    elif rest:
        p.error('unexpected arguments')
    elif args.until_pid is not None:
        fd = os.pidfd_open(args.until_pid)
        try:
            run_worker(None, fd)
        finally:
            os.close(fd)
    else:
        run_worker(None)


if __name__ == '__main__':
    main()
