#!/usr/bin/env python3
"""Inject the optional boot supervisor, verify the result, and publish a new ZIP.

Usage: python3 patch_firmware.py INPUT.zip --output-dir dist
No device connection or firmware installation is performed.
"""

import argparse
import copy
import configparser
import gzip
import io
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tarfile
import tempfile
import zipfile

from check_firmware import bounded_read, compare_firmware, inspect_firmware, sha256, UnsupportedFirmware


ROOT = Path(__file__).resolve().parent
HOOK_NAME = 'config/usr/local/libexec/gr2-boot-hook.py'
BEGIN = b'# BEGIN GR2 OPTIONAL LAUNCHER HOOK 1\n'
END = b'# END GR2 OPTIONAL LAUNCHER HOOK 1\n'
HOOK_BLOCK = BEGIN + b'''# Missing Python/hook or an ordinary launcher failure continues into ursengine.
if [ -x /usr/bin/python3 ] && [ -r /usr/local/libexec/gr2-boot-hook.py ]; then
    gr2_hook_status=0
    /usr/bin/python3 -I /usr/local/libexec/gr2-boot-hook.py || gr2_hook_status=$?
    case "$gr2_hook_status" in
        130|143) exit "$gr2_hook_status" ;;
    esac
    unset gr2_hook_status
fi
''' + END + b'\n'


def archive_members(path):
    data = Path(path).read_bytes()
    if zipfile.is_zipfile(io.BytesIO(data)):
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            data = archive.read(archive.infolist()[0])
    if data.startswith(b'\x1f\x8b'):
        with gzip.GzipFile(fileobj=io.BytesIO(data)) as stream:
            data = bounded_read(stream)
    with tarfile.open(fileobj=io.BytesIO(data), mode='r:') as archive:
        return [(copy.deepcopy(m), archive.extractfile(m).read() if m.isfile() else None)
                for m in archive]


def shell_check(data):
    subprocess.run(['bash', '-n'], input=data, check=True, capture_output=True, timeout=10)


def inject(runrs):
    if BEGIN in runrs or b'gr2-boot-hook' in runrs:
        raise UnsupportedFirmware('Boot hook is already present; use an original update')
    matches = list(re.finditer(rb'(?m)^until[ \t]+false;[ \t]*do[ \t]*\r?$', runrs))
    if len(matches) != 1:
        raise UnsupportedFirmware('Expected one unambiguous vendor restart-loop anchor')
    shell_check(runrs)
    patched = runrs[:matches[0].start()] + HOOK_BLOCK + runrs[matches[0].start():]
    shell_check(patched)
    return patched


def metadata(member, modified=False):
    values = member.get_info()
    # Header checksum changes when size/header encoding changes; it is not
    # ownership, permissions, timestamp, or other filesystem metadata.
    values.pop('chksum', None)
    values['pax_headers'] = dict(member.pax_headers)
    if modified:
        values.pop('size', None)
        values['pax_headers'].pop('size', None)
    return values


def verify_patch(source, result, hook, *, reference=None):
    original = inspect_firmware(source)
    modified = inspect_firmware(result)
    left = {m.name.rstrip('/'): (m, data) for m, data in archive_members(source)}
    right = {m.name.rstrip('/'): (m, data) for m, data in archive_members(result)}
    expected_additions = {HOOK_NAME, 'config/usr/local', 'config/usr/local/libexec'} - left.keys()
    if set(right) - set(left) != expected_additions or set(left) - set(right):
        raise UnsupportedFirmware('Verification failed: unexpected archive member changes')
    for name, (member, data) in left.items():
        other, content = right[name]
        if metadata(member, name == 'runrs') != metadata(other, name == 'runrs'):
            raise UnsupportedFirmware('Verification failed: metadata changed for ' + name)
        if name == 'runrs':
            if content != inject(data):
                raise UnsupportedFirmware('Verification failed: unexpected runrs change')
        elif content != data:
            raise UnsupportedFirmware('Verification failed: vendor content changed for ' + name)
    for name in expected_additions:
        member, content = right[name]
        expected_mode = 0o644 if name == HOOK_NAME else 0o755
        if member.uid != 0 or member.gid != 0 or member.mode != expected_mode:
            raise UnsupportedFirmware('Verification failed: added member permissions')
        if name != HOOK_NAME and not member.isdir():
            raise UnsupportedFirmware('Verification failed: expected directory')
    if right[HOOK_NAME][1] != hook:
        raise UnsupportedFirmware('Verification failed: supervisor content mismatch')
    compile(hook, HOOK_NAME, 'exec')
    return {
        'input_sha256': original['input_sha256'],
        'comparison': compare_firmware(original, reference),
        'output_sha256': modified['input_sha256'],
        'model_assessment': modified['assessment'],
        'changed_vendor_members': ['runrs'],
        'added_members': sorted(expected_additions),
        'vendor_engine_unchanged': original['engine_sha256'] == modified['engine_sha256'],
        'untouched_vendor_content_and_metadata_verified': True,
        'shell_syntax_verified': True,
        'hook_python_syntax_verified': True,
        'hardware_install_or_boot_verified': False,
    }


def build(source, output_dir, test_evidence=None, *, reference=None):
    source, output_dir = Path(source), Path(output_dir)
    inspect_firmware(source)  # Heuristics and archive safety, never a hash allowlist.
    # Version is retained for vendor-compatible output naming, not used to admit
    # or reject a firmware release. No supported-version list exists.
    match = re.match(r'gr2_fw_(\d+\.\d+\.\d+)-', source.name)
    if not match:
        raise UnsupportedFirmware('Cannot retain vendor filename version; use the original update filename')
    hook = (ROOT / 'boot/gr2-boot-hook.py').read_bytes()
    compile(hook, HOOK_NAME, 'exec')
    members = archive_members(source)
    names = {m.name.rstrip('/') for m, _ in members}
    if HOOK_NAME in names:
        raise UnsupportedFirmware('Update already contains the supervisor')
    for parent in ('config', 'config/usr', 'config/usr/local', 'config/usr/local/libexec'):
        existing = [m for m, _ in members if m.name.rstrip('/') == parent]
        if existing and not existing[0].isdir():
            raise UnsupportedFirmware('Expected directory at ' + parent)
    for index, (member, data) in enumerate(members):
        if member.name == 'runrs':
            new_data = inject(data)
            member.size = len(new_data)
            member.pax_headers.pop('size', None)
            members[index] = member, new_data
            break
    for name in ('config/usr/local', 'config/usr/local/libexec', HOOK_NAME):
        if name in names:
            continue
        member = tarfile.TarInfo(name)
        member.uid = member.gid = 0
        member.uname = member.gname = 'root'
        member.mode = 0o644 if name == HOOK_NAME else 0o755
        member.type = tarfile.REGTYPE if name == HOOK_NAME else tarfile.DIRTYPE
        member.size = len(hook) if name == HOOK_NAME else 0
        members.append((member, hook if name == HOOK_NAME else None))
    tar_bytes = io.BytesIO()
    archive_format = tarfile.PAX_FORMAT if any(m.pax_headers for m, _ in members) else tarfile.GNU_FORMAT
    with tarfile.open(fileobj=tar_bytes, mode='w:', format=archive_format) as archive:
        for member, data in members:
            archive.addfile(member, io.BytesIO(data) if data is not None else None)
    compressed = io.BytesIO()
    with gzip.GzipFile(fileobj=compressed, mode='wb', filename='', mtime=0) as stream:
        stream.write(tar_bytes.getvalue())
    basename = 'gr2_fw_' + match[1] + '-' + sha256(tar_bytes.getvalue())[:8]
    output_dir.mkdir(parents=True, exist_ok=True)
    output = output_dir / (basename + '.zip')
    report_path = output.with_suffix('.report.json')
    if output.exists() or report_path.exists():
        raise FileExistsError('Refusing to overwrite existing output: ' + str(output))
    # Validate in a private directory before publishing either artifact.
    with tempfile.TemporaryDirectory(prefix='.gr2-build-', dir=output_dir) as temporary:
        temporary = Path(temporary)
        staged = temporary / output.name
        with zipfile.ZipFile(staged, 'w', compression=zipfile.ZIP_STORED) as archive:
            info = zipfile.ZipInfo(basename + '.tgz', date_time=(1980, 1, 1, 0, 0, 0))
            archive.writestr(info, compressed.getvalue())
        report = verify_patch(source, staged, hook, reference=reference)
        report['automated_tests'] = test_evidence or {'status': 'not run by library build()'}
        staged_report = temporary / report_path.name
        staged_report.write_text(json.dumps(report, indent=2) + '\n')
        os.link(staged, output)  # Atomic, exclusive publication: never replace an input.
        try:
            os.link(staged_report, report_path)
        except BaseException:
            output.unlink()
            raise
    return output, report_path


def run_tests():
    command = [sys.executable, '-m', 'unittest', '-q', 'test_check_firmware',
               'test_boot_hook', 'test_patch_firmware']
    result = subprocess.run(command, cwd=ROOT, capture_output=True, text=True, timeout=60)
    if result.returncode:
        raise UnsupportedFirmware('Local tests failed; no update published:\n' + result.stderr[-4000:])
    return {'status': 'passed', 'command': command, 'stdout': result.stdout,
            'stderr': result.stderr, 'scope': 'host simulation and archive verification; no hardware'}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source', type=Path)
    parser.add_argument('--output-dir', type=Path, default=Path('dist'))
    parser.add_argument("--compare", type=Path, help="reference firmware archive (default 1.8.4 manifest)")
    args = parser.parse_args()
    try:
        test_evidence = run_tests()
        output, report = build(args.source, args.output_dir, test_evidence, reference=args.compare)
    except (OSError, ValueError, configparser.Error, tarfile.TarError, zipfile.BadZipFile, EOFError,
            subprocess.SubprocessError) as error:
        parser.exit(1, 'REFUSED: ' + str(error) + '\n')
    print(output)
    print(report)


if __name__ == '__main__':
    main()
