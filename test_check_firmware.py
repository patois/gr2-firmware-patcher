import io
from pathlib import Path
import tarfile
import tempfile
import unittest
import zipfile

from check_firmware import UnsupportedFirmware, compare_firmware, inspect_firmware
from firmware_fixtures import ROOT, VENDOR_ZIPS, RELEASE_190, synthetic_update


class FirmwareIdentityTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.reference = synthetic_update(Path(self.tmp.name))
        self.output = Path(self.tmp.name) / "gr2_fw_1.8.4-b214c0dd.zip"

    def rebuild(self, change=None, extra=None):
        with zipfile.ZipFile(self.reference) as archive:
            inner = archive.namelist()[0]
            payload = archive.read(inner)
        rebuilt = io.BytesIO()
        with tarfile.open(fileobj=io.BytesIO(payload), mode="r:*") as source:
            with tarfile.open(fileobj=rebuilt, mode="w:gz") as target:
                for member in source:
                    data = source.extractfile(member).read() if member.isfile() else None
                    if change:
                        member, data = change(member, data)
                    target.addfile(member, io.BytesIO(data) if data is not None else None)
                if extra:
                    member, data = extra
                    target.addfile(member, io.BytesIO(data) if data is not None else None)
        with zipfile.ZipFile(self.output, "w") as archive:
            archive.writestr(inner, rebuilt.getvalue())
        return self.output

    def test_all_supplied_gr2_archives(self):
        # Fixed test fixtures, not a discovery/acceptance list for the tool.
        # Adding a new or patched update beside the source must not break tests.
        references = (*VENDOR_ZIPS, ROOT / 'gr2_fw_1.8.2-d781eb47.tar')
        for path in (self.reference, *references):
            if not path.is_file():
                continue
            with self.subTest(path=path.name):
                result = inspect_firmware(path)
                if path == RELEASE_190:
                    self.assertEqual(compare_firmware(result)["changes"],
                                     {"added": [], "removed": [], "modified": ["ursengine"]})
                self.assertEqual(result["model"], "GR-2")
                self.assertEqual(result["assessment"], "matches heuristics")

    def test_comparison_tracks_changes_by_area(self):
        report = inspect_firmware(self.reference)
        members = report["members"]
        boot = "config/boot/firmware/config.txt"
        service = "config/etc/systemd/system/rs.service"
        del members[boot]
        members["config/root/config-audio.sh"] = {"sha256": "new"}
        for name in ("runrs", service):
            members[name]["sha256"] = "changed"
        result = compare_firmware(report, self.reference)
        self.assertEqual(result["changes"], {
            "added": ["config/root/config-audio.sh"], "removed": [boot],
            "modified": [service, "runrs"]})
        self.assertEqual(result["affected_groups"], {
            "startup": ["runrs"], "services": [service], "boot": [boot],
            "audio_usb": ["config/root/config-audio.sh"], "engine": []})

    def test_repack_preserves_identity(self):
        self.assertEqual(inspect_firmware(self.rebuild())["model"], "GR-2")

    def test_invalid_engine_under_gr2_filename_is_refused(self):
        def modify(member, data):
            if member.name == "ursengine":
                data = b"GR-MEGA or unknown engine"
                member.size = len(data)
            return member, data
        with self.assertRaisesRegex(UnsupportedFirmware, "ARM64 ELF"):
            inspect_firmware(self.rebuild(modify))

    def test_unknown_valid_engine_and_new_version_are_accepted(self):
        def modify(member, data):
            if member.name == "ursengine":
                data += b"unfamiliar engine build"
                member.size = len(data)
            return member, data
        path = self.rebuild(modify).rename(Path(self.tmp.name) / "gr2_fw_99.12.7-future.zip")
        self.assertEqual(inspect_firmware(path)["model"], "GR-2")

    def test_changed_script_hash_and_equivalent_service_are_accepted(self):
        def modify(member, data):
            if member.name == "runrs":
                data += b"\n# future vendor comment\n"
            if member.name.endswith("/rs.service"):
                data = data.replace(b"bash runrs", b"/bin/bash /home/gr2/runrs")
            if data is not None:
                member.size = len(data)
            return member, data
        self.assertEqual(inspect_firmware(self.rebuild(modify))["model"], "GR-2")

    def test_other_model_payload_disguised_with_gr2_filename_is_refused(self):
        def modify(member, data):
            if member.name == "config/root/configall.sh":
                data = data.replace(b'echo "GR-2"', b'echo "GR-MEGA"')
                member.size = len(data)
            return member, data
        with self.assertRaisesRegex(UnsupportedFirmware, "does not identify GR-2"):
            inspect_firmware(self.rebuild(modify))

    def test_legacy_startup_path_is_refused(self):
        def modify(member, data):
            if member.name == "runrs":
                data = data.replace(b"/home/gr2", b"/opt/other-model")
                member.size = len(data)
            return member, data
        with self.assertRaisesRegex(UnsupportedFirmware, "runrs working directory"):
            inspect_firmware(self.rebuild(modify))

    def test_version_text_is_not_an_acceptance_gate(self):
        path = self.rebuild().rename(Path(self.tmp.name) / "gr2_fw_1.8.3-b214c0dd.zip")
        self.assertEqual(inspect_firmware(path)["model"], "GR-2")

    def test_generic_outer_name_is_accepted_from_payload_evidence(self):
        path = self.rebuild().rename(Path(self.tmp.name) / "firmware.zip")
        self.assertEqual(inspect_firmware(path)["model"], "GR-2")

    def test_other_model_filename_is_refused(self):
        path = self.rebuild().rename(Path(self.tmp.name) / "grmega_fw_1.8.4-b214c0dd.zip")
        with self.assertRaisesRegex(UnsupportedFirmware, "outside scope"):
            inspect_firmware(path)

    def test_duplicate_engine_is_refused(self):
        member = tarfile.TarInfo("ursengine")
        member.size = 1
        with self.assertRaisesRegex(UnsupportedFirmware, "Duplicate"):
            inspect_firmware(self.rebuild(extra=(member, b"x")))

    def test_traversal_is_refused(self):
        member = tarfile.TarInfo("config/../../runrs")
        member.size = 1
        with self.assertRaisesRegex(UnsupportedFirmware, "Unsafe"):
            inspect_firmware(self.rebuild(extra=(member, b"x")))

    def test_symlink_is_refused(self):
        member = tarfile.TarInfo("config/etc/launcher")
        member.type = tarfile.SYMTYPE
        member.linkname = "/home/gr2/runrs"
        with self.assertRaisesRegex(UnsupportedFirmware, "member type"):
            inspect_firmware(self.rebuild(extra=(member, None)))

    def test_corrupt_archive_is_rejected(self):
        self.output.write_bytes(b"not an update")
        with self.assertRaises(zipfile.BadZipFile):
            inspect_firmware(self.output)


if __name__ == "__main__":
    unittest.main()
