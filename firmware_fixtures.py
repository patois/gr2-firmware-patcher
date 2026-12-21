"""Small synthetic test input and optional local vendor archives."""
import io
from pathlib import Path
import struct
import tarfile
import zipfile

ROOT = Path(__file__).resolve().parent
RELEASE_190 = ROOT / 'gr2_fw_1.9.0-e2edb3df.zip'
VENDOR_ZIPS = (ROOT / 'gr2_fw_1.8.2-d781eb47.zip',
               ROOT / 'gr2_fw_1.8.3-f68b9695.zip',
               ROOT / 'gr2_fw_1.8.4-b214c0dd.zip', RELEASE_190)


def synthetic_update(directory):
    path = directory / 'gr2_fw_0.0.1-test.zip'
    engine = bytearray(64)
    engine[:7] = b'\x7fELF\x02\x01\x01'
    struct.pack_into('<HH', engine, 16, 2, 183)
    files = {
        'ursengine': engine,
        'runrs': b'cd /home/gr2\nEXEC=./ursengine\nuntil false; do\n    $EXEC\ndone\n',
        'config/root/configall.sh': b'echo "GR-2" > gadget/product\n',
        'config/etc/systemd/system/rs.service': (
            b'[Service]\nWorkingDirectory=/home/gr2\nUser=root\nExecStart=bash runrs\n'),
        'config/boot/firmware/config.txt': b'# synthetic boot settings\n',
    }
    payload = io.BytesIO()
    with tarfile.open(fileobj=payload, mode='w:gz') as archive:
        for name, data in files.items():
            member = tarfile.TarInfo(name)
            member.size = len(data)
            member.mode = 0o755 if name in ('ursengine', 'runrs') else 0o644
            archive.addfile(member, io.BytesIO(data))
    with zipfile.ZipFile(path, 'w') as archive:
        archive.writestr(path.stem + '.tgz', payload.getvalue())
    return path
