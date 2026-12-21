import importlib.util
import os
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import unittest
from unittest import mock


def module(name):
    spec = importlib.util.spec_from_file_location(name, Path(__file__).parent/'tools'/(name+'.py'))
    value = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(value)
    return value


fix = module('usb_audio_fix')
installer = module('install_usb_audio_fix')


class USBFix(unittest.TestCase):
    def registers(self):
        r = bytearray(4096)
        for offset, value in ((0x40, 0x4f54280a), (0x814, 15),
                              (0x81c, 1 << 19), (0xb60, 0x80048310)):
            struct.pack_into('<I', r, offset, value)
        return r

    def test_only_recovery_mask_changes_for_queued_iso_out(self):
        r = self.registers()
        before = bytes(r)
        self.assertTrue(fix.maintain(r, lambda ep: '  req test: 784 bytes @buffer, 0 done, res -115\n'))
        expected = bytearray(before)
        struct.pack_into('<I', expected, 0x814, 31)
        self.assertEqual(r, expected)
        self.assertFalse(fix.maintain(r, lambda ep: self.fail('Already enabled')))

    def test_unknown_controller_mask_inactive_bulk_and_empty_are_untouched(self):
        for off, value in ((0x40, 0), (0x814, 0), (0x814, 0x20f),
                           (0x81c, 0), (0xb60, 0x80040310),
                           (0xb60, 0x80088310)):
            with self.subTest(offset=off, value=value):
                r = self.registers()
                struct.pack_into('<I', r, off, value)
                before = bytes(r)
                self.assertFalse(fix.maintain(r, lambda ep: 'req test: 784 bytes @buffer'))
                self.assertEqual(r, before)
        r = self.registers()
        before = bytes(r)
        self.assertFalse(fix.maintain(r, lambda ep: 'request list (head,head):\n'))
        self.assertEqual(r, before)

    def test_mask_is_rechecked_after_endpoint_snapshot(self):
        r = self.registers()
        def snapshot(ep):
            struct.pack_into('<I', r, 0x814, 0x20f)
            return 'req test: 784 bytes @buffer'
        self.assertFalse(fix.maintain(r, snapshot))
        self.assertEqual(struct.unpack_from('<I', r, 0x814)[0], 0x20f)

    def test_missing_endpoint_snapshot_is_safe(self):
        r = self.registers()
        def missing(ep):
            raise FileNotFoundError()
        self.assertFalse(fix.maintain(r, missing))

    def test_install_idempotence_and_exact_script_removal(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            script = '#!/bin/bash\nset -eu\n'+installer.ORIGINAL+'\n'
            (root/'launch.sh').write_text(script)
            (root/'launch.sh').chmod(0o751)
            (root/'launcher.py').write_text('pass\n')
            installer.install(root)
            installer.install(root)
            self.assertIn(installer.WRAPPED, (root/'launch.sh').read_text())
            self.assertEqual((root/'launch.sh').stat().st_mode & 0o777, 0o751)
            self.assertEqual((root/'usb_audio_fix.py').read_bytes(), Path(fix.__file__).read_bytes())
            installer.install(root, True)
            installer.install(root, True)
            self.assertEqual((root/'launch.sh').read_text(), script)

    def test_unknown_entry_refused_without_writes(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            (root/'launch.sh').write_text('custom launcher\n')
            (root/'launcher.py').write_text('pass\n')
            with self.assertRaises(ValueError):
                installer.install(root)
            self.assertFalse((root/'usb_audio_fix.py').exists())
            self.assertEqual((root/'launch.sh').read_text(), 'custom launcher\n')

    def test_exec_preserves_pid_status_fd_arguments_and_return_code(self):
        with tempfile.TemporaryDirectory() as d:
            target = Path(d)/'launcher.py'
            target.write_text('import os,sys\nos.write(int(os.environ["GR2_BOOT_STATUS_FD"]), '
                              'str(os.getpid()).encode()+b" READY\\n")\n'
                              'assert sys.argv[1:]==["--list"]\nsys.exit(17)\n')
            read, write = os.pipe()
            try:
                process = subprocess.Popen([sys.executable, fix.__file__, '--launcher', str(target), '--list'],
                                           env=dict(os.environ, GR2_BOOT_STATUS_FD=str(write)), pass_fds=(write,))
                os.close(write)
                write = None
                self.assertEqual(os.read(read, 100), str(process.pid).encode()+b' READY\n')
                self.assertEqual(process.wait(timeout=5), 17)
            finally:
                os.close(read)
                if write is not None:
                    os.close(write)

    def test_capable_launcher_owns_worker_without_fork(self):
        with tempfile.TemporaryDirectory() as d:
            target = Path(d)/'launcher.py'
            target.touch()
            (target.parent/'gr2launcher').mkdir()
            (target.parent/'gr2launcher/usb_recovery.py').touch()
            with mock.patch.dict(os.environ, {}), mock.patch.object(fix, 'affected', return_value=True), \
                    mock.patch.object(os, 'fork') as fork, mock.patch.object(os, 'execv') as execute:
                for extra in ([], ['--check'], ['--ui-fd', '7']):
                    with mock.patch.object(sys, 'argv', ['helper', '--launcher', str(target), *extra]):
                        fix.main()
                        self.assertEqual(os.environ.get('GR2_USB_RECOVERY'), None if extra else '1')
                fork.assert_not_called()
                self.assertEqual(execute.call_count, 3)

    def test_worker_creation_failure_still_executes_launcher(self):
        with tempfile.TemporaryDirectory() as d:
            target = Path(d)/'launcher.py'
            target.write_text('pass\n')
            with mock.patch.object(sys, 'argv', ['usb_audio_fix', '--launcher', str(target)]), \
                    mock.patch.object(fix, 'affected', return_value=True), \
                    mock.patch.object(os, 'fork', side_effect=OSError('unavailable')), \
                    mock.patch.object(os, 'execv') as execute:
                fix.main()
            execute.assert_called_once_with(sys.executable,
                                            [sys.executable, '-I', str(target.resolve())])


if __name__ == '__main__':
    unittest.main()
