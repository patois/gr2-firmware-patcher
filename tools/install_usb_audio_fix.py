#!/usr/bin/env python3
"""Install/remove the optional USB workaround in writable launcher storage."""
import argparse
import os
from pathlib import Path
import stat
import tempfile

ORIGINAL = 'exec /usr/bin/python3 -I "$ROOT/launcher.py" "$@"'
WRAPPED = 'exec /usr/bin/python3 -I "$ROOT/usb_audio_fix.py" --launcher "$ROOT/launcher.py" "$@"'


def atomic(path, data, mode):
    if path.is_symlink():
        raise ValueError('Refusing to replace a symlink: '+str(path))
    fd, name = tempfile.mkstemp(prefix='.usb-audio-fix-', dir=path.parent)
    temporary = Path(name)
    try:
        with os.fdopen(fd, 'wb') as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
            os.fchmod(f.fileno(), mode)
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


def install(root, remove=False):
    root = root.resolve()
    launch = root/'launch.sh'
    if not (root/'launcher.py').is_file():
        raise ValueError('Not a launcher directory')
    text = launch.read_text()
    previous, replacement = (WRAPPED, ORIGINAL) if remove else (ORIGINAL, WRAPPED)
    if text.count(previous) != 1 and text.count(replacement) != 1:
        raise ValueError('Unrecognized launcher entry; no files changed')
    if not remove:
        source = Path(__file__).with_name('usb_audio_fix.py').read_bytes()
        atomic(root/'usb_audio_fix.py', source, 0o644)
    if previous in text:
        atomic(launch, text.replace(previous, replacement).encode(), stat.S_IMODE(launch.stat().st_mode))


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('launcher', type=Path)
    p.add_argument('--remove', action='store_true')
    a = p.parse_args()
    root = a.launcher.resolve()
    if root != Path('/media/internal/gr2-launcher'):
        p.error('Only /media/internal/gr2-launcher is supported; stock OS paths are forbidden')
    install(root, a.remove)
    print('USB workaround '+('removed' if a.remove else 'installed')+' in writable launcher storage')


if __name__ == '__main__':
    main()
