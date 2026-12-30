# SPDX-License-Identifier: GPL-3.0-or-later
"""The settings stored on a Pro 2 (and the first Ultimate): button maps, sticks, triggers and vibration.

The messages and the layout come from TheJayMann/8bitdo-spec (public domain), who read and wrote a Pro 2
(2dc8:6003). paulocezarvjr/8bitdo-linux read the same record from an Ultimate receiver (2dc8:3109) and wrote it
back unchanged. The other product numbers use the same record in 8BitDo's software; nobody has published a test.
So nothing is written unless the whole record looks familiar, and every write is read back.
"""
from __future__ import annotations

import math
import re
import struct
import time
from dataclasses import dataclass
from pathlib import Path

from .hidraw import SYSFS, DeviceError

SIZE, CHUNK = 1652, 45
WRITE, READ, COMMIT = 1, 2, 6
ON = 0x20200911
FLAGS = {0, 0x20190000, 0x20190911, 0x20200000, ON, 0xFFFFFFFF}
PRODUCTS = {"6003": "Pro 2", "6006": "Pro 2", "3010": "Pro 2 Wired", "3109": "Ultimate (first model)"}
WITH_CHECK = ("6006", "3010", "3109")  # these want a checksum with each message

FUNCTIONS = {"A": 1 << 13, "B": 1 << 12, "X": 1 << 4, "Y": 1 << 5, "L1": 1 << 10, "R1": 1 << 11, "L2": 1 << 14,
             "R2": 1 << 15, "L3": 1 << 1, "R3": 1 << 2, "Select": 1 << 3, "Start": 1, "Star": 1 << 16,
             "Home": 1 << 17, "Up": 1 << 9, "Down": 1 << 8, "Left": 1 << 7, "Right": 1 << 6,
             "Screenshot": 1 << 22, "Turbo": 1 << 23, "Auto turbo": 1 << 24, "Off": 0}
NAMES = {code: name for name, code in FUNCTIONS.items()}
BUTTONS = ("A", "B", "X", "Y", "L1", "R1", "L2", "R2", "L3", "R3", "Select", "Start", "Star", "Home",
           "Up", "Down", "Left", "Right", "P1", "P2")  # in the record's order; P1 and P2 are on the back
SWITCHES = {"Flip left stick left/right": 0, "Flip left stick up/down": 1, "Flip right stick left/right": 2,
            "Flip right stick up/down": 3, "Swap the sticks": 4, "Swap L2 and R2": 7,
            "Swap D-pad and left stick": 8}
NAMES_AT, RUMBLE, STICKS, TRIGGERS, SPECIAL, MAPS, MACROS = 20, 116, 152, 176, 200, 224, 476
LIMIT = {STICKS: 128, TRIGGERS: 255}


class Config:
    def __init__(self, raw: bytes):
        self.raw = bytearray(raw)

    def clone(self) -> Config:
        return Config(self.raw)

    def __eq__(self, other):
        return isinstance(other, Config) and self.raw == other.raw

    def _u32(self, at: int) -> int:
        return struct.unpack_from("<I", self.raw, at)[0]

    def check(self) -> None:
        """Raises unless this is the record we know. The rest of the module may then rely on it."""
        def need(ok):
            if not ok:
                raise ValueError("This controller stores its settings in a way this app doesn't know, "
                                 "so it leaves them alone.")
        need(len(self.raw) == SIZE)
        mode, slot = struct.unpack_from("<2H", self.raw, 16)
        need(mode <= 4 and slot <= 2)
        for i in range(3):
            need(self._u32(i * 4) in FLAGS)
            for at, size in ((RUMBLE, 12), (STICKS, 8), (TRIGGERS, 8), (SPECIAL, 8), (MAPS, 84), (MACROS, 392)):
                need(self._u32(at + i * size) in FLAGS)
            if self._u32(RUMBLE + i * 12) == ON:
                need(all(math.isfinite(v) and 0 <= v <= 1 for v in struct.unpack_from("<2f", self.raw, RUMBLE + i * 12 + 4)))
            for at in (STICKS, TRIGGERS):
                if self._u32(at + i * 8) == ON:
                    a = self.raw[at + i * 8 + 4:at + i * 8 + 8]
                    need(a[0] < a[1] <= LIMIT[at] and a[2] < a[3] <= LIMIT[at])
            if self._u32(MAPS + i * 84) == ON:
                need(all(v & (v - 1) == 0 for v in struct.unpack_from("<20I", self.raw, MAPS + i * 84 + 4)))

    # ---- what a profile holds, or what the controller does without one
    def _on(self, at: int, size: int, profile: int) -> bool:
        return self._u32(at + profile * size) == ON

    def button(self, profile: int, button: str) -> str:
        if not self._on(MAPS, 84, profile):
            return button if button in FUNCTIONS else "Off"
        code = self._u32(MAPS + profile * 84 + 4 + BUTTONS.index(button) * 4)
        return NAMES.get(code, "Other")

    def rumble(self, profile: int) -> list[float]:
        return list(struct.unpack_from("<2f", self.raw, RUMBLE + profile * 12 + 4)) if self._on(RUMBLE, 12, profile) \
            else [1.0, 1.0]

    def ranges(self, section: int, profile: int) -> list[int]:
        """Left start, left end, right start, right end."""
        if self._on(section, 8, profile):
            return list(self.raw[section + profile * 8 + 4:section + profile * 8 + 8])
        return [0, 128, 0, 128] if section == STICKS else [77, 255, 77, 255]

    def switches(self, profile: int) -> int:
        return self._u32(SPECIAL + profile * 8 + 4) if self._on(SPECIAL, 8, profile) else 0

    # ---- changes. The first one to an unused profile fills all of it with the normal values.
    def _use(self, profile: int) -> None:
        for at, size, values in (
                (RUMBLE, 12, lambda: struct.pack("<2f", *self.rumble(profile))),
                (STICKS, 8, lambda: bytes(self.ranges(STICKS, profile))),
                (TRIGGERS, 8, lambda: bytes(self.ranges(TRIGGERS, profile))),
                (SPECIAL, 8, lambda: struct.pack("<I", self.switches(profile))),
                (MAPS, 84, lambda: struct.pack("<20I", *(FUNCTIONS[self.button(profile, b)] for b in BUTTONS)))):
            if not self._on(at, size, profile):
                value = values()
                struct.pack_into(f"<I{len(value)}s", self.raw, at + profile * size, ON, value)
        struct.pack_into("<I", self.raw, profile * 4, ON)
        name = slice(NAMES_AT + profile * 32, NAMES_AT + profile * 32 + 32)
        if not any(self.raw[name]):  # a profile without a name can't be selected; this is what 8BitDo's app writes
            self.raw[name] = b"\xff" * 32

    def set_button(self, profile: int, button: str, function: str) -> None:
        self._use(profile)
        struct.pack_into("<I", self.raw, MAPS + profile * 84 + 4 + BUTTONS.index(button) * 4, FUNCTIONS[function])

    def set_rumble(self, profile: int, side: int, value: float) -> None:
        self._use(profile)
        struct.pack_into("<f", self.raw, RUMBLE + profile * 12 + 4 + side * 4, min(1.0, max(0.0, value)))

    def set_range(self, profile: int, section: int, which: int, value: int) -> None:
        now = self.ranges(section, profile)
        start = which - which % 2
        low, high = (0, now[start + 1] - 10) if which % 2 == 0 else (now[start] + 10, LIMIT[section])
        self._use(profile)
        self.raw[section + profile * 8 + 4 + which] = max(low, min(high, value))

    def flip(self, profile: int, bit: int) -> None:
        self._use(profile)
        struct.pack_into("<I", self.raw, SPECIAL + profile * 8 + 4, self.switches(profile) ^ 1 << bit)

    def reset(self, profile: int) -> None:
        """Every button, stick and motor normal again. Macros stay."""
        for at, size in ((RUMBLE, 12), (STICKS, 8), (TRIGGERS, 8), (SPECIAL, 8), (MAPS, 84)):
            struct.pack_into("<I", self.raw, at + profile * size, 0)
        self._use(profile)


@dataclass(frozen=True)
class Pad:
    product: str
    path: str

    @property
    def name(self) -> str:
        return PRODUCTS[self.product]


def discover(root: Path = SYSFS) -> list[Pad]:
    """Cable or receiver only. Opens nothing."""
    found = {}
    for node in sorted(root.glob("hidraw*")):
        try:
            hid = (node / "device").resolve(strict=True)
            match = re.fullmatch(r"0003:2DC8:([0-9A-F]{4})\.[0-9A-F]+", hid.name)
            if not match or match[1] not in PRODUCTS:
                continue
            known = b"\x85\x81" in (hid / "report_descriptor").read_bytes()
        except OSError:
            continue  # unplugged while we looked
        if known or match[1] not in found:  # the interface with report 0x81 if there is one
            found[match[1]] = Pad(match[1], f"/dev/{node.name}")
    return list(found.values())


def crc16(data: bytes) -> int:
    """CRC-16/MODBUS."""
    crc = 0xFFFF
    for byte in data:
        crc ^= byte
        for _ in range(8):
            crc = crc >> 1 ^ (0xA001 if crc & 1 else 0)
    return crc


class Settings:
    def __init__(self, transport, product: str):
        self.t, self.with_check = transport, product in WITH_CHECK

    def _ask(self, command: int, sub: int = 0, data: bytes = b"", offset: int = 0, tries: int = 6) -> bytes:
        size, total = len(data), SIZE if command != COMMIT else 0
        check = crc16(data) if self.with_check else 0
        packet = struct.pack("<3B2H2H2I", 0x81, size + 17, 4, command, sub, size, check, total, offset) + data
        for _ in range(tries):
            self.t.write(packet.ljust(64, b"\0"))
            deadline = time.monotonic() + 0.5
            while (left := deadline - time.monotonic()) > 0:
                r = self.t.read(left)
                if r is None:
                    break
                if len(r) < 18 or r[:3] != b"\x02\x04\x04" or struct.unpack_from("<H", r, 4)[0] != command:
                    continue  # button presses arrive here too
                if command == COMMIT:
                    return b""
                if (struct.unpack_from("<H", r, 6)[0], struct.unpack_from("<H", r, 14)[0]) == (size, offset):
                    return r[18:18 + size]
        raise DeviceError("The controller did not answer. Use its USB cable and turn it on in D-input mode "
                          "(on a Pro 2, the switch on the back at D).")

    def _read(self) -> bytes:
        out = bytearray()
        while len(out) < SIZE:
            piece = self._ask(READ, data=bytes(min(CHUNK, SIZE - len(out))), offset=len(out))
            if not piece:
                raise DeviceError("The controller's answer was cut short.")
            out += piece
        return bytes(out)

    def _write(self, raw: bytes) -> None:
        for at in range(0, SIZE, CHUNK):
            self._ask(WRITE, data=bytes(raw[at:at + CHUNK]), offset=at)
        self._ask(COMMIT, sub=0x15)

    def load(self) -> Config:
        self.t.drain()
        config = Config(self._read())
        if self._read() != config.raw:
            raise DeviceError("The controller gave two different answers. Try again.")
        config.check()
        return config

    def save(self, new: Config, expected: Config | None = None) -> Config:
        """``expected`` is what the caller last read. None puts back a backup, whatever is there now."""
        new.check()
        old = Config(self._read()) if expected is None else self.load()
        if expected is not None and old != expected:
            raise DeviceError("The controller's settings changed since they were read. Read them again first.")
        try:
            self._write(new.raw)
            stored = self._read()
        except DeviceError as exc:
            raise DeviceError(f"{exc} The settings may be half written. Connect it again and restore the backup.") from exc
        if stored != new.raw:
            if expected is None:
                raise DeviceError("The controller did not store the backup. Connect it again and try once more.")
            self._write(old.raw)
            raise DeviceError("The controller stored something different, so its earlier settings were put back.")
        return Config(stored)
