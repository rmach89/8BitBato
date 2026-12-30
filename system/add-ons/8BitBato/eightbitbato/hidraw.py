# SPDX-License-Identifier: GPL-3.0-or-later
"""Finds the settings interface of each device and passes reports to it.

Only interface 2 of known 8BitDo products is ever opened. For the keyboard its
report descriptor must also have the reports we use. Finding devices opens nothing.
"""
from __future__ import annotations

import os
import re
import select
import time
from dataclasses import dataclass
from pathlib import Path

SYSFS = Path("/sys/class/hidraw")
# product id: (what it is, how it is connected)
PRODUCTS = {
    "5200": ("keyboard", "cable"), "5209": ("keyboard", "cable"),
    "5201": ("keyboard", "receiver"), "5205": ("mouse", "cable"), "5206": ("mouse", "receiver"),
}


class DeviceError(OSError):
    """The device could not be opened, or did not answer as expected."""


@dataclass(frozen=True)
class Found:
    kind: str
    link: str
    path: str
    product: str


def _keyboard_settings(descriptor: bytes) -> bool:
    """Usage page 0x8C with reports 0x52 and 0x54."""
    return (descriptor.startswith(b"\x05\x8c") and b"\x85\x52" in descriptor
            and b"\x85\x54" in descriptor)


def discover(root: Path = SYSFS) -> list[Found]:
    found = []
    for node in sorted(root.glob("hidraw*")):
        try:
            hid = (node / "device").resolve(strict=True)
            match = re.fullmatch(r"0003:2DC8:([0-9A-F]{4})\.[0-9A-F]+", hid.name)
            if not match or match[1] not in PRODUCTS:
                continue
            if (hid.parent / "bInterfaceNumber").read_text().strip() != "02":
                continue
            kind, link = PRODUCTS[match[1]]
            if (kind, link) == ("keyboard", "cable") and not _keyboard_settings(
                    (hid / "report_descriptor").read_bytes()):
                continue
            found.append(Found(kind, link, f"/dev/{node.name}", match[1]))
        except OSError:
            continue  # unplugged while we looked
    return found


def pick(kind: str, found: list[Found]) -> Found | None:
    """The cable connection if there is one, else the receiver."""
    mine = sorted((f for f in found if f.kind == kind), key=lambda f: f.link)
    return mine[0] if mine else None


class Hidraw:
    def __init__(self, path: str):
        try:
            self.fd = os.open(path, os.O_RDWR | os.O_NONBLOCK)
        except PermissionError as exc:
            raise DeviceError("No permission to open the device. On Batocera, run this as root.") from exc
        except OSError as exc:
            raise DeviceError("The device was unplugged.") from exc

    def write(self, packet: bytes) -> None:
        try:
            if os.write(self.fd, packet) != len(packet):
                raise DeviceError("The device did not take the whole message.")
        except DeviceError:
            raise
        except OSError as exc:
            raise DeviceError("The device stopped responding. Was it unplugged?") from exc

    def read(self, timeout: float) -> bytes | None:
        ready, _, _ = select.select([self.fd], [], [], max(0.0, timeout))
        if not ready:
            return None
        try:
            return os.read(self.fd, 256)
        except OSError as exc:
            raise DeviceError("The device stopped responding. Was it unplugged?") from exc

    def drain(self) -> None:
        """Drop old reports, so an answer cannot be mistaken for one to an earlier question."""
        end = time.monotonic() + 0.25
        while time.monotonic() < end and self.read(0) is not None:
            pass

    def close(self) -> None:
        if self.fd >= 0:
            os.close(self.fd)
            self.fd = -1
