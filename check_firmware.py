#!/usr/bin/env python3
"""Read-only GR-2 firmware identity gate and file comparison.

Usage: python3 check_firmware.py gr2_fw_1.8.4-b214c0dd.zip
Exit 0: payload matches GR-2 model and startup-layout heuristics.
Exit 1: unsupported, inconsistent, or malformed input; do not patch it.

No version allowlists or reference hashes are used for acceptance. Hashes in
the output are an audit manifest only. Heuristics are not authentication or
a guarantee of boot compatibility. Nothing is extracted or executed.
"""

import argparse
import configparser
import gzip
import hashlib
import io
import json
from pathlib import Path, PurePosixPath
import re
import shlex
import struct
import tarfile
import zipfile


MAX_BYTES = 128 * 1024 * 1024
MAX_MEMBERS = 4096
INSPECT_CONTENT = {"ursengine", "runrs", "config/root/configall.sh",
                   "config/etc/systemd/system/rs.service"}


class UnsupportedFirmware(ValueError):
    """The input cannot be safely admitted to the supported patching path."""


def sha256(data):
    return hashlib.sha256(data).hexdigest()


def check_model_filename(name):
    # A renamed archive cannot establish identity; explicit other-model names
    # are nevertheless a useful contradiction to surface.
    if re.match(r"(?:grmega|gr[-_]mega)(?:[_-]|\.)", name, re.I):
        raise UnsupportedFirmware(
            f"GR-MEGA filename {name!r}: this model is outside scope"
        )


def check_payload(content):
    missing = INSPECT_CONTENT - content.keys()
    if missing:
        raise UnsupportedFirmware(f"Missing model/startup evidence: {sorted(missing)}")
    engine = content["ursengine"]
    if (len(engine) < 64 or engine[:7] != b"\x7fELF\x02\x01\x01"
            or struct.unpack_from("<HH", engine, 16) not in ((2, 183), (3, 183))):
        raise UnsupportedFirmware("ursengine is not a little-endian ARM64 ELF executable")

    def script_lines(name):
        text = content[name].decode("utf-8").replace("\\\n", "")
        return [shlex.split(line, comments=True) for line in
                text.splitlines()]

    gadget = script_lines("config/root/configall.sh")
    products = [line[1] for line in gadget if len(line) == 4
                and line[0] == "echo" and line[2] == ">"
                and line[3].endswith("/product")]
    if products != ["GR-2"]:
        raise UnsupportedFirmware(
            f"Primary USB gadget does not identify GR-2: {products!r}"
        )
    # configall-pi5.sh also ships in genuine GR-2 updates and says GR-MEGA.
    # Do not classify the whole archive by a broad search for that string.
    runrs = script_lines("runrs")
    if not any(line == ["cd", "/home/gr2"] for line in runrs):
        raise UnsupportedFirmware("Unsupported runrs working directory; expected /home/gr2")
    if not any(line in (["EXEC=./ursengine"], ["EXEC=/home/gr2/ursengine"])
               for line in runrs):
        raise UnsupportedFirmware("Unsupported runrs engine selection")
    if not any(line == ["$EXEC"] or line == ["${EXEC}"] for line in runrs):
        raise UnsupportedFirmware("Cannot identify runrs engine invocation")
    if not any(line == ["until", "false;", "do"] for line in runrs):
        raise UnsupportedFirmware("Cannot identify runrs restart-loop anchor")

    service = configparser.ConfigParser(interpolation=None)
    service.read_string(content["config/etc/systemd/system/rs.service"].decode("utf-8"))
    if not service.has_section("Service"):
        raise UnsupportedFirmware("Missing rs.service Service section")
    config = service["Service"]
    start = shlex.split(config.get("ExecStart", ""))
    if (config.get("WorkingDirectory") != "/home/gr2"
            or config.get("User", "root") != "root"
            or len(start) != 2 or PurePosixPath(start[0]).name != "bash"
            or start[1] not in ("runrs", "/home/gr2/runrs")):
        raise UnsupportedFirmware("Unsupported rs.service launcher or working directory")
    return ["Primary USB gadget product is GR-2", "Engine is an ARM64 ELF executable",
            "rs.service starts runrs as root in /home/gr2",
            "runrs selects ursengine and contains the expected restart-loop anchor"]


def bounded_read(stream):
    data = stream.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
        raise UnsupportedFirmware("Archive exceeds the inspection size limit")
    return data


def member_name(name, directory=False):
    clean = name.rstrip("/") if directory else name
    path = PurePosixPath(clean)
    if (not clean or path.is_absolute() or "\\" in clean
            or any(p in ("", ".", "..") for p in clean.split("/"))):
        raise UnsupportedFirmware(f"Unsafe or ambiguous archive member: {name!r}")
    return clean


def inspect_firmware(path):
    """Return identity and a content manifest; reject unsupported boot inputs."""
    path = Path(path)
    check_model_filename(path.name)
    if path.stat().st_size > MAX_BYTES:
        raise UnsupportedFirmware("Input exceeds the inspection size limit")
    data = path.read_bytes()
    input_hash = sha256(data)
    if path.suffix == ".zip":
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            members = archive.infolist()
            if len(members) != 1 or members[0].is_dir():
                raise UnsupportedFirmware("Expected exactly one .tgz file in the ZIP")
            inner = members[0]
            if inner.filename != PurePosixPath(inner.filename).name:
                raise UnsupportedFirmware("Expected the .tgz at the ZIP root")
            if not inner.filename.endswith(".tgz"):
                raise UnsupportedFirmware("Expected a .tgz payload")
            check_model_filename(inner.filename)
            if inner.file_size > MAX_BYTES:
                raise UnsupportedFirmware("ZIP payload exceeds the inspection size limit")
            with archive.open(inner) as stream:
                data = bounded_read(stream)

    if data.startswith(b"\x1f\x8b"):
        with gzip.GzipFile(fileobj=io.BytesIO(data)) as stream:
            data = bounded_read(stream)

    manifest = {}
    inspected = {}
    names = set()
    with tarfile.open(fileobj=io.BytesIO(data), mode="r:") as archive:
        for index, member in enumerate(archive):
            if index >= MAX_MEMBERS:
                raise UnsupportedFirmware("Too many archive members")
            name = member_name(member.name, member.isdir())
            if name in names:
                raise UnsupportedFirmware(f"Duplicate archive member: {name}")
            names.add(name)
            if member.isdir():
                continue
            if not member.isfile() or member.sparse is not None:
                raise UnsupportedFirmware(f"Unsupported member type: {name}")
            if member.size > MAX_BYTES:
                raise UnsupportedFirmware(f"Oversized member: {name}")
            with archive.extractfile(member) as stream:
                content = bounded_read(stream)
            manifest[name] = {"size": len(content), "sha256": sha256(content)}
            if name in INSPECT_CONTENT:
                inspected[name] = content

    if "ursengine" not in manifest:
        raise UnsupportedFirmware("Missing ursengine at archive root")
    evidence = check_payload(inspected)
    return {
        "model": "GR-2", "assessment": "matches heuristics", "evidence": evidence,
        "input_sha256": input_hash, "engine_sha256": manifest["ursengine"]["sha256"],
        "startup_layout": "/home/gr2/runrs -> /home/gr2/ursengine",
        "members": manifest,
        "limits": [
            "Heuristic model/layout assessment; no vendor signature authentication",
            "Other configuration files are inventoried, not certified as stock",
            "Does not establish installability or successful boot on hardware",
        ],
    }


def file_hashes(report):
    return {name: entry["sha256"] for name, entry in report["members"].items()}


def compare_firmware(report, reference=None):
    """Compare original file contents only, independently of admission checks."""
    if reference is None:
        baseline = json.loads(Path(__file__).with_name("baseline.json").read_text())
    else:
        previous = inspect_firmware(reference)
        baseline = dict(filename=Path(reference).name, input_sha256=previous["input_sha256"],
                        files=file_hashes(previous))
    old, new = baseline["files"], file_hashes(report)
    changes = {
        "added": sorted(new.keys() - old.keys()),
        "removed": sorted(old.keys() - new.keys()),
        "modified": sorted(k for k in old.keys() & new.keys() if old[k] != new[k]),
    }
    changed = set().union(*changes.values())
    groups = {
        "startup": lambda p: p in ("runrs", "config/etc/rc.local", "config/etc/spla.sh"),
        "services": lambda p: "/systemd/" in p or p.endswith(".service"),
        "audio_usb": lambda p: p.startswith(("config/root/config", "config/root/remove_gadget"))
                     or any(word in p.lower() for word in ("audio", "usb", "alsa", "midi")),
        "boot": lambda p: p.startswith("config/boot/"),
        "engine": lambda p: p == "ursengine",
    }
    return {
        "reference": baseline["filename"],
        "reference_sha256": baseline["input_sha256"],
        "changes": changes,
        "affected_groups": {group: sorted(p for p in changed if matches(p))
                            for group, matches in groups.items()},
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("firmware", type=Path)
    parser.add_argument("--compare", type=Path, help="reference firmware archive (default 1.8.4 manifest)")
    args = parser.parse_args()
    try:
        report = inspect_firmware(args.firmware)
        report["comparison"] = compare_firmware(report, args.compare)
        print(json.dumps(report, indent=2))
    except (OSError, ValueError, configparser.Error, tarfile.TarError,
            zipfile.BadZipFile, EOFError) as error:
        parser.exit(1, f"REFUSED: {error}\n")


if __name__ == "__main__":
    main()
