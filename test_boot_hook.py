import importlib.util
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import Mock, patch

from patch_firmware import HOOK_BLOCK


ROOT = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location('gr2_boot_hook', ROOT / 'boot/gr2-boot-hook.py')
hook = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = hook
spec.loader.exec_module(hook)


class BootSelectionTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        root = Path(self.tmp.name).resolve()
        self.settings = hook.Settings(mountinfo=root/'mountinfo', sys_dev_block=root/'sys',
                                      media=root/'media', internal=root/'media/internal',
                                      discovery_seconds=0)
        self.settings.internal.mkdir(parents=True)
        self.settings.sys_dev_block.mkdir()
        self.usb = self.settings.media / 'USB disk'
        self.usb.mkdir()
        self.topology = root/'devices/usb1/1-1/block/sda/sda1'
        self.topology.mkdir(parents=True)
        (self.settings.sys_dev_block/'8:1').symlink_to(self.topology)
        self.write_mounts(internal=True, usb=True)

    def write_mounts(self, internal=False, usb=False):
        lines = []
        for enabled, point, device, filesystem, source in (
                (internal, self.settings.internal, '179:3', 'btrfs', '/dev/mmcblk0p3'),
                (usb, self.usb, '8:1', 'vfat', '/dev/sda1')):
            if enabled:
                escaped = str(point).replace(' ', r'\040')
                lines.append(f'42 1 {device} / {escaped} rw - {filesystem} {source} rw\n')
        self.settings.mountinfo.write_text(''.join(lines))

    def launcher(self, point):
        directory = point/'gr2-launcher'
        directory.mkdir(exist_ok=True)
        (directory/'launch.sh').write_text('#!/bin/bash\nexit 0\n')
        return directory

    def test_usb_has_priority_and_mount_spaces_are_decoded(self):
        self.launcher(self.settings.internal)
        usb = self.launcher(self.usb)
        self.assertEqual(hook.select_launcher(self.settings), usb)

    def test_ordinary_usb_does_not_suppress_internal(self):
        internal = self.launcher(self.settings.internal)
        self.assertEqual(hook.select_launcher(self.settings), internal)

    def test_unmounted_directory_is_not_a_launcher(self):
        self.launcher(self.settings.internal)
        self.launcher(self.usb)
        self.write_mounts()
        self.assertIsNone(hook.select_launcher(self.settings))

    def test_missing_launchers_returns_stock(self):
        self.assertIsNone(hook.select_launcher(self.settings))

    def test_usb_disable_marker_bypasses_both_launchers(self):
        self.launcher(self.settings.internal)
        (self.launcher(self.usb)/'disabled').touch()
        self.assertIsNone(hook.select_launcher(self.settings))

    def test_internal_disable_marker_does_not_disable_usb(self):
        (self.launcher(self.settings.internal)/'disabled').touch()
        usb = self.launcher(self.usb)
        self.assertEqual(hook.select_launcher(self.settings), usb)

    def test_internal_disable_without_usb_returns_stock(self):
        (self.launcher(self.settings.internal)/'disabled').touch()
        self.assertIsNone(hook.select_launcher(self.settings))

    def test_pending_vendor_update_bypasses_usb_and_internal(self):
        self.launcher(self.settings.internal)
        self.launcher(self.usb)
        for name in ('latest_gr2_fw.zip', 'gr2_fw_99.1.0-custom.zip', 'gr2_fw_test.tce'):
            with self.subTest(name=name):
                file = self.settings.internal/name
                file.touch()
                self.assertIsNone(hook.select_launcher(self.settings))
                file.unlink()

    def test_sata_sd_name_is_not_treated_as_usb(self):
        internal = self.launcher(self.settings.internal)
        self.launcher(self.usb)
        (self.settings.sys_dev_block/'8:1').unlink()
        sata = Path(self.tmp.name)/'devices/ata1/block/sda/sda1'
        sata.mkdir(parents=True)
        (self.settings.sys_dev_block/'8:1').symlink_to(sata)
        self.assertEqual(hook.select_launcher(self.settings), internal)

    def test_launcher_symlink_cannot_escape_mount(self):
        elsewhere = Path(self.tmp.name).resolve()/'outside'
        elsewhere.mkdir()
        self.launcher(elsewhere)
        (self.usb/'gr2-launcher').symlink_to(elsewhere/'gr2-launcher')
        self.assertIsNone(hook.select_launcher(self.settings))

    def test_discovery_deadline_is_bounded(self):
        self.settings.discovery_seconds = 0.05
        start = time.monotonic()
        self.assertIsNone(hook.select_launcher(self.settings))
        self.assertLess(time.monotonic() - start, 1)

    def test_late_usb_mount_preempts_available_internal(self):
        self.settings.discovery_seconds = .3
        self.launcher(self.settings.internal)
        expected = self.launcher(self.usb)
        self.write_mounts(internal=True)
        before = self.settings.mountinfo.read_text()
        escaped = str(self.usb).replace(' ', r'\040')
        def mount_usb():
            temporary = self.settings.mountinfo.with_suffix('.next')
            temporary.write_text(before + f'43 1 8:1 / {escaped} rw - vfat /dev/sda1 rw\n')
            temporary.replace(self.settings.mountinfo)
        timer = threading.Timer(.05, mount_usb)
        timer.start()
        try:
            self.assertEqual(hook.select_launcher(self.settings), expected)
        finally:
            timer.join()

    def test_multiple_usb_launchers_have_deterministic_order(self):
        first = self.settings.media/'AAA'
        first.mkdir()
        expected = self.launcher(first)
        self.launcher(self.usb)
        with self.settings.mountinfo.open('a') as stream:
            stream.write(f'43 1 8:1 / {first} rw - vfat /dev/sda1 rw\n')
        self.assertEqual(hook.select_launcher(self.settings), expected)

    def test_bad_mountinfo_refuses_discovery(self):
        self.settings.mountinfo.write_text('malformed\n')
        with self.assertRaises(ValueError):
            hook.select_launcher(self.settings)


class SupervisionTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.directory = Path(self.tmp.name)
        self.settings = hook.Settings(startup_seconds=.25, heartbeat_seconds=.15,
                                      terminate_seconds=.1, kill_seconds=.1)

    def run_launcher(self, script):
        (self.directory/'launch.sh').write_text(script)
        start = time.monotonic()
        hook.supervise(self.directory, self.settings)
        self.assertLess(time.monotonic() - start, 3)

    def test_successful_app_exit_returns_to_caller(self):
        self.run_launcher('printf "READY\\n" >&"$GR2_BOOT_STATUS_FD"\n'
                          'sleep .03\nprintf completed > app-exited\nexit 5\n')
        self.assertEqual((self.directory/'app-exited').read_text(), 'completed')

    def test_alive_menu_can_run_beyond_startup_deadline(self):
        self.run_launcher('printf "READY\\n" >&"$GR2_BOOT_STATUS_FD"\n'
                          'for i in 1 2 3 4 5 6 7 8; do\n'
                          'printf "PING\\n" >&"$GR2_BOOT_STATUS_FD"\nsleep .04\ndone\n'
                          'printf completed > app-exited\n')
        self.assertTrue((self.directory/'app-exited').exists())

    def test_startup_hang_is_terminated(self):
        self.run_launcher('sleep 10\nprintf bad > should-not-exist\n')
        self.assertFalse((self.directory/'should-not-exist').exists())

    def test_heartbeat_hang_is_terminated(self):
        self.run_launcher('printf "READY\\n" >&"$GR2_BOOT_STATUS_FD"\n'
                          'sleep 10\nprintf bad > should-not-exist\n')
        self.assertFalse((self.directory/'should-not-exist').exists())

    def test_shell_syntax_failure_returns_to_caller(self):
        self.run_launcher('if [ broken\n')

    def test_ignored_termination_is_escalated(self):
        self.run_launcher('trap "" TERM\nwhile :; do sleep .02; done\n')

    def test_termination_gives_launcher_a_cleanup_opportunity(self):
        self.run_launcher("trap 'printf cleaned > cleanup; exit 0' TERM\n"
                          'while :; do sleep .02; done\n')
        self.assertEqual((self.directory/'cleanup').read_text(), 'cleaned')

    def test_denied_probe_does_not_prevent_escalation(self):
        child = Mock(pid=1234)
        self.settings.terminate_seconds = 0
        with patch.object(hook.os, 'killpg', side_effect=[
                None, PermissionError(), None, ProcessLookupError()]) as send:
            hook.stop_group(child, self.settings)
        send.assert_any_call(child.pid, hook.signal.SIGKILL)

    def test_denied_signals_are_reported_and_bounded(self):
        self.settings.terminate_seconds = self.settings.kill_seconds = 0
        with patch.object(hook.os, 'killpg', side_effect=PermissionError()), patch.object(hook, 'log') as log:
            hook.stop_group(Mock(pid=1234), self.settings)
        log.assert_called_with('Could not confirm launcher group exit after SIGKILL')

    def test_children_left_by_exiting_entry_are_terminated(self):
        self.run_launcher('(sleep .5; printf leaked > orphan) &\nexit 0\n')
        time.sleep(.6)
        self.assertFalse((self.directory/'orphan').exists())

    def test_invalid_protocol_returns_to_caller(self):
        self.run_launcher('printf "NOT READY\\n" >&"$GR2_BOOT_STATUS_FD"\nsleep 10\n')

    def test_missing_entry_returns_error_without_leaking_pipe(self):
        # bash starts successfully, reports its missing file and exits.
        hook.supervise(self.directory, self.settings)

    def test_vendor_return_codes_are_not_forwarded_by_shell_hook(self):
        for status in (0, 1, 2, 3, 4, 5, 127):
            with self.subTest(status=status):
                program = self.directory/'hook.py'
                program.write_text(f'raise SystemExit({status})\n')
                block = HOOK_BLOCK.replace(b'/usr/bin/python3', os.fsencode(sys.executable))
                block = block.replace(b'/usr/local/libexec/gr2-boot-hook.py', os.fsencode(program))
                result = subprocess.run(['bash'], input=block+b'printf STOCK\n',
                                        capture_output=True, timeout=3)
                self.assertEqual(result.returncode, 0)
                self.assertEqual(result.stdout, b'STOCK')

    def test_service_stop_codes_do_not_start_vendor_engine(self):
        for status in (130, 143):
            with self.subTest(status=status):
                program = self.directory/'hook.py'
                program.write_text(f'raise SystemExit({status})\n')
                block = HOOK_BLOCK.replace(b'/usr/bin/python3', os.fsencode(sys.executable))
                block = block.replace(b'/usr/local/libexec/gr2-boot-hook.py', os.fsencode(program))
                result = subprocess.run(['bash'], input=block+b'printf STOCK\n',
                                        capture_output=True, timeout=3)
                self.assertEqual(result.returncode, status)
                self.assertEqual(result.stdout, b'')


if __name__ == '__main__':
    unittest.main()
