#!/usr/bin/python3
"""Optional GR-2 launcher supervisor. No hardware access or engine replacement.

Status protocol on GR2_BOOT_STATUS_FD: READY\n once, then PING\n at least
every ten seconds, while the menu OR its supervised app session is healthy.
Returning always hands control to the vendor runrs; SIGINT/SIGTERM are special
return codes so the injected shell block can propagate a service stop.
"""

from dataclasses import dataclass
import os
from pathlib import Path
import re
import selectors
import signal
import subprocess
import time


@dataclass
class Settings:
    mountinfo: Path = Path('/proc/self/mountinfo')
    sys_dev_block: Path = Path('/sys/dev/block')
    media: Path = Path('/media')
    internal: Path = Path('/media/internal')
    discovery_seconds: float = 2.0
    startup_seconds: float = 15.0
    heartbeat_seconds: float = 10.0
    terminate_seconds: float = 2.0
    kill_seconds: float = 1.0


@dataclass(frozen=True)
class Mount:
    point: Path
    device: str
    filesystem: str
    source: str


def log(message):
    print('gr2-boot: ' + message, flush=True)


def unescape_mount(value):
    return re.sub(r'\\([0-7]{3})', lambda m: chr(int(m[1], 8)), value)


def mounts(settings):
    result = []
    for line in settings.mountinfo.read_text().splitlines():
        left, separator, right = line.partition(' - ')
        a, b = left.split(), right.split()
        if not separator or len(a) < 6 or len(b) < 3:
            raise ValueError('Malformed mountinfo; skipping custom boot')
        result.append(Mount(Path(unescape_mount(a[4])), a[2], b[0],
                            unescape_mount(b[1])))
    return result


def inside(path, parent):
    try:
        path.relative_to(parent)
        return True
    except ValueError:
        return False


def usb_mount(mount, settings):
    if (not inside(mount.point, settings.media) or mount.point == settings.media
            or inside(mount.point, settings.internal)
            or mount.filesystem in ('overlay', 'tmpfs', 'nfs', 'nfs4', 'cifs')):
        return False
    # Follow the block device's kernel topology, not a /dev/sd* name heuristic.
    try:
        device = (settings.sys_dev_block / mount.device).resolve(strict=True)
        return any(re.fullmatch(r'usb\d+', p.name) for p in (device,) + tuple(device.parents))
    except OSError:
        return False


def internal_mounted(entries, settings):
    return any(m.point == settings.internal and m.source.startswith('/dev/')
               and m.filesystem not in ('overlay', 'tmpfs', 'nfs', 'nfs4', 'cifs')
               for m in entries)


def pending_update(settings):
    # Match the prepared ZIP and additional files the vendor searches at boot.
    for path in settings.internal.iterdir():
        if path.name == 'latest_gr2_fw.zip' or (
                path.name.startswith('gr2_fw_') and path.suffix in ('.zip', '.tce')):
            return True
    return False


def candidate(mountpoint):
    directory = mountpoint / 'gr2-launcher'
    try:
        root = mountpoint.resolve(strict=True)
        directory = directory.resolve(strict=True)
        if not inside(directory, root) or not directory.is_dir():
            return None, False
        if (directory / 'disabled').exists():
            return None, True
        entry = directory / 'launch.sh'
        if entry.is_file() and inside(entry.resolve(strict=True), directory):
            return directory, False
    except OSError:
        pass
    return None, False


def select_launcher(settings, stopped=lambda: False):
    deadline = time.monotonic() + settings.discovery_seconds
    while not stopped():
        entries = mounts(settings)
        has_internal = internal_mounted(entries, settings)
        if has_internal and pending_update(settings):
            log('Prepared firmware update present; continuing to stock')
            return None
        usb = sorted({m.point for m in entries if usb_mount(m, settings)}, key=str)
        choices = []
        for mountpoint in usb:
            directory, disabled = candidate(mountpoint)
            if disabled:
                log('USB recovery marker present; continuing to stock')
                return None
            if directory is not None:
                choices.append(directory)
        if choices:
            if len(choices) > 1:
                log('Multiple USB launchers; choosing first mount path in lexical order')
            return choices[0]
        if time.monotonic() >= deadline:
            if has_internal:
                directory, disabled = candidate(settings.internal)
                return None if disabled else directory
            return None
        time.sleep(min(0.1, max(0, deadline - time.monotonic())))
    return None


def group_exists(child):
    child.poll()  # Reap the leader before probing its remaining children.
    try:
        os.killpg(child.pid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        # macOS can deny a probe while orphaned descendants are exiting.
        # Keep waiting within the grace period and allow escalation.
        return True


def stop_group(child, settings):
    # Also collect children left behind after launch.sh returned. No daemonizing
    # or detached systemd services are permitted by the launcher contract.
    for sig, grace in ((signal.SIGTERM, settings.terminate_seconds),
                       (signal.SIGKILL, settings.kill_seconds)):
        try:
            os.killpg(child.pid, sig)
        except ProcessLookupError:
            break
        except PermissionError as error:
            log(f'Cannot send {sig.name} to launcher group {child.pid}: {error}')
        deadline = time.monotonic() + grace
        while group_exists(child):
            if time.monotonic() >= deadline:
                break
            time.sleep(0.02)
        else:
            return
    else:
        log('Could not confirm launcher group exit after SIGKILL')


def supervise(directory, settings, stopped=lambda: False):
    read_fd, write_fd = os.pipe()
    child = None
    try:
        os.set_blocking(read_fd, False)
        env = dict(os.environ, GR2_BOOT_PROTOCOL='1',
                   GR2_BOOT_STATUS_FD=str(write_fd), GR2_LAUNCHER_DIR=str(directory),
                   GR2_BOOT_RETURN='ursengine')
        child = subprocess.Popen(['/bin/bash', str(directory / 'launch.sh')],
                                 cwd=str(directory), env=env, stdin=subprocess.DEVNULL,
                                 pass_fds=(write_fd,), start_new_session=True)
        os.close(write_fd)
        write_fd = None
        log('Starting ' + str(directory / 'launch.sh'))
        ready = False
        deadline = time.monotonic() + settings.startup_seconds
        buffered = b''
        with selectors.DefaultSelector() as selector:
            selector.register(read_fd, selectors.EVENT_READ)
            while child.poll() is None and not stopped():
                now = time.monotonic()
                if now >= deadline:
                    log('Launcher ' + ('heartbeat' if ready else 'startup') + ' timed out')
                    break
                if not selector.select(min(0.1, deadline - now)):
                    continue
                chunk = os.read(read_fd, 1024)
                if not chunk:
                    log('Launcher closed its supervision channel')
                    break
                buffered += chunk
                if len(buffered) > 4096:
                    log('Invalid launcher status stream')
                    break
                invalid = False
                while b'\n' in buffered:
                    line, buffered = buffered.split(b'\n', 1)
                    if line == b'READY':
                        if not ready:
                            log('Launcher ready')
                        ready = True
                        deadline = time.monotonic() + settings.heartbeat_seconds
                    elif line == b'PING' and ready:
                        deadline = time.monotonic() + settings.heartbeat_seconds
                    else:
                        invalid = True
                        break
                if invalid:
                    log('Launcher did not follow boot protocol 1')
                    break
        log('Launcher finished; exit status ' + str(child.poll()))
    finally:
        if child is not None:
            stop_group(child, settings)
        os.close(read_fd)
        if write_fd is not None:
            os.close(write_fd)


def main():
    interrupted = 0

    def stop(signum, frame):
        nonlocal interrupted
        interrupted = signum

    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    settings = Settings()
    try:
        directory = select_launcher(settings, lambda: interrupted != 0)
        if directory is not None and not interrupted:
            # Recheck just before launch in case an update was staged during discovery.
            if (internal_mounted(mounts(settings), settings) and pending_update(settings)):
                log('Update appeared during discovery; continuing to stock')
            else:
                supervise(directory, settings, lambda: interrupted != 0)
    except Exception as error:
        log('Optional launcher skipped: ' + str(error))
    return 128 + interrupted if interrupted else 0


if __name__ == '__main__':
    raise SystemExit(main())
