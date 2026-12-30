# SPDX-License-Identifier: GPL-3.0-or-later
"""Firmware updates for older 8BitDo controllers, the way fwupd's ebitdo plugin does them.

Follows fwupd/plugins/ebitdo (LGPL-2.1-or-later, Richard Hughes), which 8BitDo helped with. The files are the ones
8BitDo let fwupd share, each pinned by its SHA-256. The part of the controller that takes updates is never
overwritten, so an update that stops halfway can be run again.

Every model looks the same once it is in update mode, so the app first reads the model and version while the
controller is running, then only goes on when the same version shows up in update mode on the same USB port.
"""
from __future__ import annotations

import ctypes
import errno
import fcntl
import hashlib
import json
import os
import re
import struct
import threading
import time
import urllib.request
from dataclasses import dataclass
from pathlib import Path

from . import store
from .hidraw import DeviceError, Hidraw

USB = Path("/sys/bus/usb/devices")
BUS = Path("/dev/bus/usb")
PENDING = store.HOME / "firmware-pending.json"
FILES = os.environ.get("EIGHTBITBATO_FIRMWARE", "https://raw.githubusercontent.com/fwupd/8bitdo-firmware/"
                       "916353227845598e29a6cffb087316d22526a462/releases/")


@dataclass(frozen=True)
class Release:
    model: str
    products: tuple[str, ...]
    version: int
    path: str
    sha256: str


RELEASES = (
    Release("SN30 Pro+", ("6002",), 602, "SN30_Pro%2B/6.02/Firmware_SN30_Pro%2B_V6.02.dat",
            "937a0920db2a2601d3496fed463d4f6f3a3f286da5f0d7ee29447597766f1169"),
    Release("M30", ("5006",), 201, "M30/2.01/M30_Firmware_V2.01.dat",
            "158c4b39757048204eba76cd94e33faf087408a6ad79f027b6253ab0a69d5287"),
    Release("SN30 Pro / SF30 Pro", ("6000", "6001"), 137,
            "SF30_Pro-SN30_Pro/1.37/Firmware_SF30%26SN30_Pro_V1.37.dat",
            "fb290342a5e1839e68342106c912fa8db0ef746c8b9d700fecf3f0966232838e"),
)
BOOT = (("2dc8", "5750"), ("0483", "5750"))  # the second is shared with others, so its maker is checked too

# message kinds
DATA, HEADER, DONE, VERSION, SET_ID, ACK, UPDATE, ID, GET_ID = 0, 1, 2, 4, 6, 0x14, 0x16, 0x19, 0x1A
KEYS = (0x186976E5, 0xCAC67ACD, 0x38F27FEE, 0x0A4948F1, 0xB75B7753, 0x1F8FFA5C, 0xBFF8CF43, 0xC4936167,
        0x92BD03F0, 0x5573C6ED, 0x57D8845B, 0x827197AC, 0xB91901C9, 0x3917EDFE, 0xBCD6344F, 0xCF9E23B5)


def text(version: int) -> str:
    return f"{version // 100}.{version % 100:02}"


# ---- finding controllers
@dataclass(frozen=True)
class Connected:
    port: str
    release: Release | None  # None: it is in update mode
    version: int = 0


def _attr(device: Path, name: str) -> str:
    try:
        return (device / name).read_text(errors="replace").strip()
    except OSError:
        return ""


def in_update_mode(root: Path = USB) -> list[str]:
    ports = []
    for device in sorted(root.glob("*")):
        ids = (_attr(device, "idVendor"), _attr(device, "idProduct"))
        if ids in BOOT and (ids[0] == "2dc8" or _attr(device, "manufacturer").lower().startswith("8bitdo")):
            ports.append(device.name)
    return ports


def read_version(node: Path) -> int:
    """Asks a running controller. Two answers must agree, because button presses arrive the same way."""
    descriptor = (node / "device/report_descriptor").read_bytes()
    forms = [(bytes((0, 5, 0, 0x21, 1, 0)).ljust(65, b"\0"), b"\x22"),
             (bytes((0x81, 5, 0, 0x21, 1)).ljust(64, b"\0"), b"\x02\x22")]
    if b"\x85\x81" in descriptor:
        forms.reverse()
    device = Hidraw(f"/dev/{node.name}")
    try:
        for question, start in forms:
            seen: list[int] = []
            for _ in range(4):
                device.drain()
                device.write(question)
                deadline = time.monotonic() + 0.4
                while (left := deadline - time.monotonic()) > 0:
                    r = device.read(left)
                    if r and r.startswith(start) and len(r) >= len(start) + 4:
                        version = struct.unpack_from("<I", r, len(start))[0]
                        if 100 <= version < 3000:
                            if version in seen:
                                return version
                            seen.append(version)
                            break
    finally:
        device.close()
    return 0


def connected(root: Path = USB) -> list[Connected]:
    found = []
    for device in sorted(root.glob("*")):
        if _attr(device, "idVendor") != "2dc8":
            continue
        for release in RELEASES:
            if _attr(device, "idProduct") in release.products:
                version = 0
                for node in sorted(device.glob(f"{device.name}:*/*/hidraw/hidraw*")):
                    try:
                        version = version or read_version(node)
                    except OSError:
                        pass
                found.append(Connected(device.name, release, version))
    return found


# ---- talking to a controller in update mode
class _Bulk(ctypes.Structure):
    _fields_ = [("ep", ctypes.c_uint), ("len", ctypes.c_uint), ("timeout", ctypes.c_uint), ("data", ctypes.c_void_p)]


class _Ioctl(ctypes.Structure):
    _fields_ = [("interface", ctypes.c_int), ("code", ctypes.c_int), ("data", ctypes.c_void_p)]


def _iowr(number: int, kind) -> int:
    return 3 << 30 | ctypes.sizeof(kind) << 16 | ord("U") << 8 | number


USBDEVFS_BULK, USBDEVFS_IOCTL = _iowr(2, _Bulk), _iowr(18, _Ioctl)
USBDEVFS_CLAIM, USBDEVFS_DISCONNECT, USBDEVFS_RESET = 0x8004550F, 0x5516, 0x5514


class UsbBoot:
    """Endpoint 1 out and 0x82 in of a controller in update mode, through the kernel's usbfs."""

    def __init__(self, port: str):
        device = USB / port
        try:
            path = BUS / f"{int(_attr(device, 'busnum')):03}/{int(_attr(device, 'devnum')):03}"
            self.fd = os.open(path, os.O_RDWR | os.O_CLOEXEC)
        except (OSError, ValueError) as exc:
            raise DeviceError("The controller in update mode could not be opened.") from exc
        try:
            fcntl.ioctl(self.fd, USBDEVFS_IOCTL, _Ioctl(0, USBDEVFS_DISCONNECT, None))
        except OSError:
            pass  # no driver had it
        try:
            fcntl.ioctl(self.fd, USBDEVFS_CLAIM, struct.pack("I", 0))
        except OSError as exc:
            os.close(self.fd)
            raise DeviceError("Something else is using the controller.") from exc

    def _transfer(self, endpoint: int, data: bytes) -> bytes:
        buffer = ctypes.create_string_buffer(data, 64)
        try:
            count = fcntl.ioctl(self.fd, USBDEVFS_BULK, _Bulk(endpoint, 64, 5000, ctypes.addressof(buffer)))
        except OSError as exc:
            raise DeviceError("The controller did not answer in time." if exc.errno == errno.ETIMEDOUT
                              else "The controller stopped responding. Was it unplugged?") from exc
        return buffer.raw[:count]

    def write(self, packet: bytes) -> None:
        self._transfer(0x01, packet)

    def read(self) -> bytes:
        return self._transfer(0x82, b"")

    def close(self, reset: bool = False) -> None:
        if reset:
            try:
                fcntl.ioctl(self.fd, USBDEVFS_RESET)
            except OSError:
                pass  # it restarts by itself
        os.close(self.fd)


def packet(subtype: int, command: int = 0, payload: bytes = b"") -> bytes:
    if len(payload) > 56:
        raise ValueError("The message is too long.")
    n = len(payload)
    head = struct.pack("<3BHBH", n + 7, 0, subtype, n + 3, command, n) if n else struct.pack("<3BHBH", 5, 0, subtype, 1, command, 0)
    return (head + payload).ljust(64, b"\0")


def images(blob: bytes) -> list[tuple[bytes, bytes]]:
    """(header, contents) of each part of a firmware file."""
    parts, at = [], 0
    while at < len(blob):
        header = blob[at:at + 28]
        size = struct.unpack_from("<I", header, 8)[0] if len(header) == 28 else 0
        contents = blob[at + 28:at + 28 + size]
        if not size or len(contents) != size:
            raise ValueError("The firmware file is damaged.")
        parts.append((header, contents))
        at += 28 + size
    return parts


class Boot:
    def __init__(self, transport):
        self.t = transport

    def _acknowledged(self) -> None:
        r = self.t.read().ljust(64, b"\0")
        _size, kind, subtype, _n, command, payload = struct.unpack_from("<3BHBH", r)
        if (kind, subtype, command, payload) != (0, UPDATE, ACK, 0):
            raise DeviceError(f"The controller refused a part of the update (code {command:02x}).")

    def version(self) -> int:
        self.t.write(packet(UPDATE, VERSION))
        r = self.t.read().ljust(64, b"\0")
        if (r[1], r[2], r[5]) != (0, UPDATE, VERSION) or struct.unpack_from("<H", r, 6)[0] < 4:
            raise DeviceError("The controller did not say which version it has.")
        return struct.unpack_from("<I", r, 8)[0]

    def flash(self, blob: bytes, progress) -> None:
        self.t.write(packet(GET_ID))
        r = self.t.read().ljust(64, b"\0")
        if (r[1], r[2]) != (0, ID) or struct.unpack_from("<H", r, 3)[0] != 36:
            raise DeviceError("The controller did not identify itself. Nothing was changed.")
        serial = struct.unpack_from("<3I", r, 5)
        parts, done = images(blob), 0
        total = sum(len(contents) for _header, contents in parts)
        for header, contents in parts:
            self.t.write(packet(UPDATE, HEADER, header))
            self._acknowledged()
            for at in range(0, len(contents), 32):
                self.t.write(packet(UPDATE, DATA, contents[at:at + 32]))
                self._acknowledged()
                done += len(contents[at:at + 32])
                progress(done / total)
            self.t.write(packet(UPDATE, SET_ID, struct.pack("<3I", *(s ^ KEYS[s & 15] for s in serial))))
            self.t.write(packet(UPDATE, DONE))
            try:
                self._acknowledged()
            except DeviceError:
                if (header, contents) != parts[-1]:
                    raise
                # after the last part these models may restart before they answer


def fetch(release: Release) -> bytes:
    with urllib.request.urlopen(FILES + release.path, timeout=30) as answer:
        blob = answer.read(1 << 22)
    if hashlib.sha256(blob).hexdigest() != release.sha256:
        raise OSError("The downloaded firmware is not the expected file. Nothing was changed.")
    return blob


class Usb:
    """The real thing, in one place so that tests and the demo can stand in for it."""
    connected, in_update_mode, fetch, open = map(staticmethod, (connected, in_update_mode, fetch, UsbBoot))
    pending_file, wait, patience = PENDING, 0.5, 180


class Updater:
    """Runs in the background; the window shows ``message`` and ``progress``."""

    def __init__(self, usb=Usb):
        self.usb = usb
        self.pads: list[Connected] = []
        self.busy = self.writing = self.cancelled = False
        self.message, self.progress, self.failed = "", None, False

    # ---- an update that was cut off leaves a note, since update mode alone doesn't say which model it is
    def pending(self) -> Release | None:
        try:
            note = json.loads(Path(self.usb.pending_file).read_text())
            return next(r for r in RELEASES if r.model == note["model"])
        except (OSError, ValueError, KeyError, TypeError, StopIteration):
            return None

    def _note(self, release: Release | None) -> None:
        path = Path(self.usb.pending_file)
        if release:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps({"model": release.model}))
        else:
            path.unlink(missing_ok=True)

    def _go(self, action) -> None:
        def run():
            try:
                action()
            except (OSError, ValueError) as exc:
                self.message, self.failed = str(exc), True
            finally:
                self.progress, self.writing, self.busy = None, False, False
        if not self.busy:
            self.busy, self.failed, self.cancelled = True, False, False
            threading.Thread(target=run, daemon=True).start()

    def look(self) -> None:
        def go():
            self.message = "Looking for controllers..."
            self.pads = self.usb.connected()
            self.message = ""
        self._go(go)

    def cancel(self) -> None:
        if not self.writing:
            self.cancelled = True

    def update(self, pad: Connected) -> None:
        """Ends with the new version on the controller, or changes nothing, or leaves a note to go on with."""
        self._go(lambda: self._update(pad))

    def resume(self) -> None:
        release = self.pending()
        if release:
            self._go(lambda: self._update(Connected("", release), again=True))

    def _update(self, pad: Connected, again: bool = False) -> None:
        release = pad.release
        if not again and not 0 < pad.version < release.version:
            raise ValueError("There is nothing to update.")
        self.message = "Downloading the firmware..."
        blob = self.usb.fetch(release)
        images(blob)
        if not again and self.usb.in_update_mode():
            raise DeviceError("Another controller is in update mode. Unplug it first.")
        self.message = (f"Now unplug the {release.model} and turn it off. Hold L1 + R1 + Start for 3 seconds until its "
                        "light blinks red, then plug the cable into the same USB port. It goes on by itself.")
        deadline = time.monotonic() + self.usb.patience
        while True:
            ports = self.usb.in_update_mode()
            if len(ports) == 1 and (again or ports[0] == pad.port):
                break
            if self.cancelled or time.monotonic() > deadline:
                raise DeviceError("Stopped. Nothing was changed." if not again else "Stopped. The update still has to be finished.")
            time.sleep(self.usb.wait)
        time.sleep(self.usb.wait)
        transport, finished = self.usb.open(ports[0]), False
        try:
            boot = Boot(transport)
            if not again and boot.version() != pad.version:
                raise DeviceError("This does not look like the same controller, so nothing was changed.")
            if self.cancelled:
                raise DeviceError("Stopped. Nothing was changed.")
            self.writing, self.progress = True, 0.0
            self.message = f"Updating the {release.model} to {text(release.version)}. Don't unplug it or turn anything off."
            self._note(release)
            try:
                boot.flash(blob, self._advance)
            except DeviceError as exc:
                raise DeviceError(f"{exc} The controller can still be updated: choose Finish the update.") from exc
            finished = True
        finally:
            transport.close(finished)
        self._note(None)
        self.pads = []
        self.message = (f"The {release.model} now has firmware {text(release.version)}. Unplug it, turn it on, "
                        "and pair it again if it doesn't connect.")

    def _advance(self, part: float) -> None:
        self.progress = part
