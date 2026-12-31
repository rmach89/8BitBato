# SPDX-License-Identifier: GPL-3.0-or-later
"""Pretend devices for the tests and for `8bitbato --demo`. They follow what the
upstream projects recorded from real ones; they do not prove a real one agrees."""
from __future__ import annotations

import struct
import tempfile
import threading
from pathlib import Path

from . import firmware, padconfig, report
from .hidraw import DeviceError, Found


class SimKeyboard:
    def __init__(self, name: str = "", slots=None):
        self.name = name.encode("utf-16-be")
        self.slots: dict[int, bytes] = dict(slots or {})  # source: type + 2 value bytes
        self.macros: dict[int, tuple[bytes, bytes]] = {}
        self.sent: list[bytes] = []
        self.queue: list[bytes] = []
        self.partial = b""
        self.knob, self.lock = 2, 0
        self.silent = False

    def _say(self, *body: int) -> None:
        self.queue.append(bytes((0x54, *body)).ljust(33, b"\0"))

    def write(self, packet: bytes) -> None:
        assert len(packet) == 33 and packet[0] == 0x52, "malformed report"
        self.sent.append(packet)
        if self.silent:
            return
        b = packet[1:]
        op = b[0]
        if op == 0x76 and b[1] == 0xFF:
            self._say(0xE4, 0x08)
            self._say(0x8A, 0x07, 0x01)  # seen unasked on real ones
        elif op == 0x80:
            self._say(0x80, len(self.name), 0, *self.name[:28])
        elif op == 0x81:
            pairs = [x for s in sorted(self.slots) for x in (s, self.slots[s][0])]
            pages = [pairs[i:i + 30] for i in range(0, len(pairs), 30)] or [[]]
            for i, page in enumerate(pages):
                self._say(0x81, *page, *[0] * (30 - len(page)), int(i < len(pages) - 1))
        elif op == 0x82:
            self._say(0x82, *[x for s in sorted(self.macros)[:7]
                             for x in (s, *struct.pack("<H", len(self.macros[s][1])), 0)])
        elif op == 0x83:
            self._say(0x83, b[1], *self.slots.get(b[1], b""))
        elif op == 0x84:
            name = self.macros[b[1]][0]
            self._say(0x84, b[1], len(name), 0, *name)
        elif op == 0x86:
            body = self.macros[b[1]][1]
            for at in range(0, len(body), 26):
                piece = body[at:at + 26]
                self._say(0x86, b[1], int(at + 26 < len(body)), *struct.pack("<H", at), len(piece), *piece)
        elif op in (0x88, 0x89):
            self._say(op, self.lock if op == 0x88 else self.knob)
        elif op in (0x78, 0x79):
            if op == 0x78:
                self.lock = b[1]
            else:
                self.knob = b[1]
            self._say(0xE4, 0x08)
        elif op == 0x70:
            self.name = b[3:3 + b[1]]
            if not b[1]:
                self.slots.clear()
                self.macros.clear()
            self._say(0xE4, 0x08)
        elif op == 0x74:
            self.macros[b[1]] = (b[4:4 + b[2]], b"")
            self._say(0xE4, 0x08)
        elif op == 0x76:
            source, more, at, size = struct.unpack_from("<BBHB", b, 1)
            self.partial = self.partial[:at] + b[6:6 + size]
            if not more:
                self.macros[source] = (self.macros[source][0], self.partial)
                self.partial = b""
                self._say(0xE4, 0x08)
        elif op == 0x77:
            self.macros.pop(b[1], None)
            self._say(0xE4, 0x08)
        elif b[:7] == bytes((0xFA, 0x03, 0x0C, 0x00, 0xAA, 0x09, 0x71)):
            source, value = b[7], b[8:14]
            value = value if value[0] == 1 else value[:3]
            if value[:3] == bytes((0x07, 0, source)):
                self.slots.pop(source, None)
            else:
                self.slots[source] = value
            self._say(0xE4, 0x08)
        else:
            self._say(0xE4, 0x09)

    def read(self, timeout: float) -> bytes | None:
        return self.queue.pop(0) if self.queue else None

    def drain(self) -> None:
        self.queue.clear()

    def close(self) -> None:
        pass


class SimMouse:
    """Replies recorded by spaghetticodez/8bitdo-retro (retro/fixtures.py, MIT)."""

    def __init__(self, relayed: bool = False, asleep: bool = False):
        self.relayed, self.asleep = relayed, asleep
        self.sent: list[bytes] = []
        self.queue: list[bytes] = []
        self.data = {
            (4, 0x04): bytearray.fromhex("50001003015001000a25022717200e01"),
            (6, 0x12): bytearray.fromhex("0601b0042003b00440066009800c0019"),
            (6, 0x0D): bytearray.fromhex("05010000fa00f401e803d007a00f" if relayed
                                         else "06020000fa00f401e803d007a00f401f"),
            (6, 0x14): bytearray.fromhex("0905020009f3000000000af4000000"),
        }

    def write(self, packet: bytes) -> None:
        assert len(packet) == 65 and packet[:2] == b"\0\1", "malformed report"
        self.sent.append(packet)
        group, command, mode = packet[2:5]
        if self.relayed:
            self.queue.append(bytes((0x21, group, command, 0x01)).ljust(64, b"\0"))
            if self.asleep:
                return
        lead, body = 0x01 if self.relayed else 0x21, packet[5:]
        if mode == 1:
            self.queue.append(bytes((lead, group, command, 0x11, *self.data[group, command])).ljust(64, b"\0"))
            return
        if command == 0x0D:
            self.data[6, 0x0D][1] = body[1]
        elif command == 0x12:
            self.data[6, 0x12][1:4] = body[1:4]
        elif command == 0x10:
            at = 5 if body[1] == 5 else 11
            self.data[6, 0x14][at:at + 4] = body[2:6]
        self.queue.append(bytes((lead, group, command, 0x14)).ljust(64, b"\0"))

    read, drain, close = SimKeyboard.read, SimKeyboard.drain, SimKeyboard.close


class SimPad:
    """A Pro 2 as TheJayMann/8bitdo-spec describes it."""

    def __init__(self, with_check: bool = True):
        config = padconfig.Config(bytes(padconfig.SIZE))
        config.set_button(0, "P1", "A")
        self.raw, self.with_check = config.raw, with_check
        self.sent: list[bytes] = []
        self.queue: list[bytes] = []
        self.writes_left = None  # tests: stop taking writes after this many

    def write(self, packet: bytes) -> None:
        assert len(packet) == 64 and packet[0] == 0x81 and packet[2] == 4, "malformed report"
        self.sent.append(packet)
        command, sub, size, check, total, at = struct.unpack_from("<4H2I", packet, 3)
        data = packet[19:19 + size]
        assert packet[1] == size + 17
        self.queue.append(bytes((3, 0x7F, 0x7F)).ljust(64, b"\0"))  # button reports come in between
        if check != (padconfig.crc16(data) if self.with_check else 0):
            return
        if command == padconfig.COMMIT:
            assert sub == 0x15
        else:
            assert total == padconfig.SIZE and at + size <= total and size <= padconfig.CHUNK
        if command == padconfig.WRITE:
            if self.writes_left == 0:
                return
            if self.writes_left is not None:
                self.writes_left -= 1
            self.raw[at:at + size] = data
        answer = self.raw[at:at + size] if command == padconfig.READ else b""
        self.queue.append((struct.pack("<4B2H", 2, 4, 4, 0, command, size) + struct.pack("<H", 0)
                           + struct.pack("<2I", total, at) + answer).ljust(64, b"\0"))

    read, drain, close = SimKeyboard.read, SimKeyboard.drain, SimKeyboard.close


class SimBoot:
    """A controller in update mode, following fwupd's ebitdo plugin."""

    def __init__(self, version: int):
        self.version, self.serial = version, (0x12345678, 0x9ABCDEF1, 0x0F1E2D3C)
        self.parts: list[tuple[bytes, bytearray]] = []
        self.unlocked = self.done = 0
        self.queue: list[bytes] = []
        self.dies_after = None  # tests: unplugged after this many chunks
        self.closed = None

    def _ack(self):
        self.queue.append(struct.pack("<3BHBH", 5, 0, 0x16, 1, 0x14, 0).ljust(64, b"\0"))

    def write(self, packet: bytes) -> None:
        assert len(packet) == 64
        size, kind, subtype, inner, command, n = struct.unpack_from("<3BHBH", packet)
        assert kind == 0 and (size, inner) == ((n + 7, n + 3) if n else (5, 1)), "malformed message"
        data = packet[8:8 + n]
        if subtype == 0x1A:
            self.queue.append((struct.pack("<3BH", 39, 0, 0x19, 36) + struct.pack("<9I", *self.serial, *[0] * 6)).ljust(64, b"\0"))
        elif command == 4:
            self.queue.append((struct.pack("<3BHBH", 11, 0, 0x16, 7, 4, 4) + struct.pack("<I", self.version)).ljust(64, b"\0"))
        elif command == 1:
            assert n == 28
            self.parts.append((data, bytearray()))
            self._ack()
        elif command == 0:
            if self.dies_after == 0:
                raise DeviceError("The controller stopped responding. Was it unplugged?")
            if self.dies_after is not None:
                self.dies_after -= 1
            self.parts[-1][1].extend(data)
            self._ack()
        elif command == 6:
            assert struct.unpack("<3I", data) == tuple(s ^ firmware.KEYS[s % 16] for s in self.serial)
            self.unlocked += 1
        elif command == 2:
            header, contents = self.parts[-1]
            assert struct.unpack_from("<I", header, 8)[0] == len(contents) and self.unlocked == len(self.parts)
            self.done += 1
            self._ack()

    def read(self) -> bytes:
        if not self.queue:
            raise DeviceError("The controller did not answer in time.")
        return self.queue.pop(0)

    def close(self, reset: bool = False) -> None:
        self.closed = reset


class SimUsb:
    """firmware.Usb with an SN30 Pro+ that goes into update mode when asked."""
    wait, patience = 0.01, 5

    def __init__(self, folder: str | None = None):
        self.version, self.port, self.boot_port = 600, "1-2", "1-2"
        self.boot: SimBoot | None = None
        self.blob = b"".join(struct.pack("<7I", 602, a, n, 0, 0, 0, 0) + bytes(i % 251 for i in range(n))
                             for a, n in ((0x8003400, 6400), (0x1018000, 1000)))
        self.ready = threading.Event()  # set: the person did the button combination
        self.arrives = None  # or by itself, after being looked for this many times
        self.pending_file = Path(folder or tempfile.mkdtemp(prefix="8bitbato-demo-")) / "pending.json"

    def connected(self):
        return [] if self.ready.is_set() else [firmware.Connected(self.port, firmware.RELEASES[0], self.version),
                                               firmware.Connected("1-3", firmware.RELEASES[1], 201)]

    def in_update_mode(self):
        if self.arrives is not None:
            self.arrives -= 1
            if self.arrives <= 0:
                self.arrives = None
                self.ready.set()
        return [self.boot_port] if self.ready.is_set() else []

    def fetch(self, release):
        return self.blob

    def open(self, port):
        self.boot = self.boot or SimBoot(self.version)
        return self.boot


class DemoControllers:
    """The parts of controllers.py the window uses. Touches no files."""
    PAIRING_FLAG, AUTO_OFF_FLAG = "pairing", "auto-off"

    def __init__(self):
        self.flags: set[str] = set()
        self.fixed: set[str] = set()

    def is_on(self, path):
        return path in self.flags

    def flag(self, path, on):
        (self.flags.add if on else self.flags.discard)(path)

    def pairing(self, on):
        self.flag(self.PAIRING_FLAG, on)

    def rows(self):
        rows = [("Ultimate 3-mode (2.4G)", "write", "Batocera has no exact profile for this pad"),
                ("Pro 2", "skip", "you mapped this pad yourself; it was left alone"),
                ("M30", "ok", "Batocera already has a profile for this exact pad")]
        return [(m, "ok", "the correct profile is in place") if m in self.fixed else (m, a, r) for m, a, r in rows]

    def apply(self, replace=False, quiet=False):
        new = [m for m, a, _ in self.rows() if a == "write" or a == "skip" and replace]
        self.fixed.update(new)
        return new


class DemoOptions:
    """The parts of options.py the window uses. No internet, no files."""

    def __init__(self):
        self.ports, self.latest, self.store, self.updated = True, "", "", False

    def ports_on(self):
        return self.ports

    def set_ports(self, on):
        self.ports = on

    def managed_by(self):
        return self.store

    def check(self):
        return self.latest

    def update(self):
        self.updated = True

    def restart(self):
        pass


class DemoReport:
    """The parts of report.py the window uses. Sends nothing."""
    MAX_WORDS, KINDS = report.MAX_WORDS, report.KINDS
    preview = staticmethod(report.preview)

    def __init__(self):
        self.problem, self.sent = None, []

    def crashed(self):
        pass

    def check(self):
        if self.problem:
            raise self.problem

    def gather(self, topic, what, kind="Something is wrong"):
        return {"summary": f"{self.KINDS[kind]}{topic}: {what}"[:80], "what": what, "system": "8BitBato, pretend devices",
                "logs": [{"name": "Controllers", "text": "\n".join(f"OK   Pretend pad {i}" for i in range(40))}]}

    def send(self, data):
        if self.problem:
            raise self.problem
        self.sent.append(data)
        return "https://github.com/rmach89/8BitBato/issues/0"


class Demo:
    """Stands in for finding and opening devices."""

    def __init__(self):
        self.controllers = DemoControllers()
        self.options = DemoOptions()
        self.report = DemoReport()
        self.usb = SimUsb()
        self.usb.arrives = 250
        self.devices = {"keyboard": SimKeyboard(), "mouse": SimMouse(), "pad": SimPad()}

    def discover(self) -> list[Found]:
        return [Found(kind, "cable", kind, "") for kind in ("keyboard", "mouse")]

    def pads(self) -> list[padconfig.Pad]:
        return [padconfig.Pad("6006", "pad")]

    def open(self, path: str):
        return self.devices[path]
