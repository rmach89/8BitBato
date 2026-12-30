# SPDX-License-Identifier: GPL-3.0-or-later
"""Pretend devices for the tests and for `8bitbato --demo`. They follow what the
upstream projects recorded from real ones; they do not prove a real one agrees."""
from __future__ import annotations

import struct

from .hidraw import Found


class SimKeyboard:
    def __init__(self, name: str = "", slots=None):
        self.name = name.encode("utf-16-be")
        self.slots: dict[int, bytes] = dict(slots or {})  # source: type + 2 value bytes
        self.macros: dict[int, tuple[bytes, bytes]] = {}
        self.sent: list[bytes] = []
        self.queue: list[bytes] = []
        self.partial = b""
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
            source, value = b[7], b[8:11]
            if value == bytes((0x07, 0, source)):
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


class Demo:
    """Stands in for finding and opening devices."""

    def __init__(self):
        self.controllers = DemoControllers()
        self.options = DemoOptions()
        self.devices = {"keyboard": SimKeyboard(), "mouse": SimMouse()}

    def discover(self) -> list[Found]:
        return [Found(kind, "cable", kind, "") for kind in self.devices]

    def open(self, path: str):
        return self.devices[path]
