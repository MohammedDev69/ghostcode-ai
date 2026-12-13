"""Verify the built Windows executable without launching it.

Checks the PE architecture, GUI subsystem, embedded manifest (asInvoker, no
requireAdministrator), icon and version resources.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path

import pefile

RT_MANIFEST = 24
RT_ICON = 3
RT_VERSION = 16
IMAGE_SUBSYSTEM_WINDOWS_GUI = 2
IMAGE_FILE_MACHINE_AMD64 = 0x8664


def _resource(pe: pefile.PE, resource_type: int) -> list[bytes]:
    payloads: list[bytes] = []
    if not hasattr(pe, "DIRECTORY_ENTRY_RESOURCE"):
        return payloads
    for entry in pe.DIRECTORY_ENTRY_RESOURCE.entries:
        if int(entry.id or -1) != resource_type:
            continue
        for item in getattr(entry.directory, "entries", []):
            for language in getattr(item.directory, "entries", []):
                data = language.data.struct
                payloads.append(
                    pe.get_data(data.OffsetToData, data.Size)
                )
    return payloads


def verify(path: Path) -> dict:
    report: dict = {"path": str(path), "exists": path.exists()}
    if not path.exists():
        report["ok"] = False
        report["errors"] = ["File does not exist"]
        return report
    data = path.read_bytes()
    report.update(
        {
            "size": len(data),
            "sha256": hashlib.sha256(data).hexdigest(),
        }
    )
    pe = pefile.PE(data=data)
    errors: list[str] = []
    machine = pe.FILE_HEADER.Machine
    subsystem = pe.OPTIONAL_HEADER.Subsystem
    report["machine"] = hex(machine)
    report["subsystem"] = subsystem
    report["pe_plus"] = pe.PE_TYPE == pefile.OPTIONAL_HEADER_MAGIC_PE_PLUS
    report["timestamp"] = pe.FILE_HEADER.TimeDateStamp

    if machine != IMAGE_FILE_MACHINE_AMD64:
        errors.append(f"Expected x64, found {hex(machine)}")
    if subsystem != IMAGE_SUBSYSTEM_WINDOWS_GUI:
        errors.append("Executable is not a windowed GUI subsystem binary")

    manifests = _resource(pe, RT_MANIFEST)
    report["manifest_count"] = len(manifests)
    if not manifests:
        errors.append("No embedded manifest")
    else:
        manifest = manifests[0].decode("utf-8", errors="replace")
        report["manifest"] = manifest
        if "asInvoker" not in manifest:
            errors.append("Manifest does not request asInvoker")
        if "requireAdministrator" in manifest or "highestAvailable" in manifest:
            errors.append("Manifest requests elevated privileges")

    icons = _resource(pe, RT_ICON)
    report["icon_count"] = len(icons)
    if not icons:
        errors.append("No icon resource")
    versions = _resource(pe, RT_VERSION)
    report["version_resources"] = len(versions)
    if not versions:
        errors.append("No version resource")

    report["errors"] = errors
    report["ok"] = not errors
    return report


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("executable", type=Path)
    parser.add_argument("--json", type=Path, default=None)
    args = parser.parse_args()
    report = verify(args.executable)
    text = json.dumps(report, indent=2)
    if args.json:
        args.json.write_text(text, encoding="utf-8")
    print(text)
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
