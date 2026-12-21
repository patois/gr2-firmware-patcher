from pathlib import Path
import io
import json
import tarfile
import tempfile
import unittest

from check_firmware import UnsupportedFirmware
from patch_firmware import ROOT, HOOK_BLOCK, HOOK_NAME, archive_members, build, inject, verify_patch
from firmware_fixtures import VENDOR_ZIPS, synthetic_update


class FirmwarePatchTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.output = Path(self.tmp.name)
        self.reference = synthetic_update(self.output)

    def test_supplied_updates_build_and_preserve_vendor_content(self):
        for source in (self.reference, *VENDOR_ZIPS):
            if not source.is_file():
                continue
            with self.subTest(source=source.name):
                output, report_path = build(source, self.output/source.stem)
                report = verify_patch(source, output, (ROOT/'boot/gr2-boot-hook.py').read_bytes())
                self.assertTrue(report['vendor_engine_unchanged'])
                self.assertTrue(report['untouched_vendor_content_and_metadata_verified'])
                self.assertFalse(report['hardware_install_or_boot_verified'])
                self.assertTrue(report_path.is_file())
                content = {m.name: data for m, data in archive_members(output)}
                self.assertIn(HOOK_NAME, content)
                self.assertEqual(content['runrs'].count(HOOK_BLOCK), 1)

    def test_comparison_uses_unpatched_input(self):
        _, report = build(self.reference, self.output/'comparison', reference=self.reference)
        self.assertEqual(json.loads(report.read_text())['comparison']['changes'],
                         {'added': [], 'removed': [], 'modified': []})

    def test_repeated_builds_are_identical_and_do_not_overwrite(self):
        source = self.reference
        first, _ = build(source, self.output/'first')
        second, _ = build(source, self.output/'second')
        self.assertEqual(first.read_bytes(), second.read_bytes())
        with self.assertRaises(FileExistsError):
            build(source, self.output/'first')

    def test_unfamiliar_version_engine_and_script_can_be_patched(self):
        # A synthetic future release exercises the complete builder, not just
        # filename parsing. Its changed engine is never executed or published.
        future = self.output/'gr2_fw_99.42.7-12345678.tgz'
        with tarfile.open(future, 'w:gz') as archive:
            for member, data in archive_members(self.reference):
                if member.name == 'ursengine':
                    data += b'synthetic unfamiliar build for patcher test'
                elif member.name == 'runrs':
                    data += b'\n# synthetic future vendor revision\n'
                if data is not None:
                    member.size = len(data)
                archive.addfile(member, io.BytesIO(data) if data is not None else None)
        output, _ = build(future, self.output/'future-output')
        self.assertTrue(output.name.startswith('gr2_fw_99.42.7-'))
        report = verify_patch(future, output, (ROOT/'boot/gr2-boot-hook.py').read_bytes())
        self.assertTrue(report['vendor_engine_unchanged'])
        self.assertTrue(report['untouched_vendor_content_and_metadata_verified'])

    def test_double_injection_is_refused(self):
        original = dict((m.name, d) for m, d in archive_members(self.reference))['runrs']
        with self.assertRaisesRegex(UnsupportedFirmware, 'already present'):
            inject(inject(original))

    def test_multiple_anchors_are_refused(self):
        original = dict((m.name, d) for m, d in archive_members(self.reference))['runrs']
        with self.assertRaisesRegex(UnsupportedFirmware, 'unambiguous'):
            inject(original + b'\nuntil false; do\nbreak\ndone\n')

    def test_original_script_survives_exactly_when_hook_is_removed(self):
        original = dict((m.name, d) for m, d in archive_members(self.reference))['runrs']
        self.assertEqual(inject(original).replace(HOOK_BLOCK, b''), original)


if __name__ == '__main__':
    unittest.main()
