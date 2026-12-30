# SPDX-License-Identifier: GPL-3.0-or-later
# Based on retro/mouse.py of spaghetticodez/8bitdo-retro:
#   Copyright (c) 2026 spaghetticodez, MIT licence (see LICENSE.8bitdo-retro).
"""8BitDo Retro R8 Mouse.

Can change what that project measured on a real mouse: the polling rate, which
of the mouse's DPI steps is active, and F13-F24 on the two right-side buttons.
Through the 2.4 GHz receiver only the wireless polling rate can be changed.
"""
from __future__ import annotations

import struct
import time
from dataclasses import dataclass, replace

from .hidraw import DeviceError

RATES = (250, 500, 1000, 2000, 4000, 8000)
QUERIES = {"version": (4, 4), "stage": (6, 0x12), "rate": (6, 0x0D), "buttons": (6, 0x14, 9, 5, 2)}


@dataclass(frozen=True)
class Settings:
    version: str
    rate: int
    rates: tuple[int, ...]
    stage: int
    dpis: tuple[int, ...]
    # Right-side buttons: 13-24 for F13-F24, 0 for off, -1 for something else
    buttons: tuple[int, int]


def frame(*body: int) -> bytes:
    return bytes((0, 1, *body)).ljust(65, b"\0")


def rate_packet(index: int, rates: tuple[int, ...]) -> bytes:
    table = struct.pack(f"<{len(rates)}H", *rates)
    return frame(6, 0x0D, 4, len(rates), index, 0, 0, 0, 0, *table)


def stage_packet(index: int, dpis: tuple[int, ...]) -> bytes:
    return frame(6, 0x12, 4, len(dpis), index, *struct.pack("<H", dpis[index]))


def button_packet(which: int, fkey: int) -> bytes:
    if which not in (0, 1) or not 13 <= fkey <= 24:
        raise ValueError("Side buttons can be set to F13-F24.")
    return frame(6, 0x10, 4, 0, 5 + which, *struct.pack("<I", 228 + fkey))


def parse(version: bytes, stage: bytes, rate: bytes, buttons: bytes, relayed: bool) -> Settings:
    count = 5 if relayed else 6
    rates = struct.unpack_from(f"<{count}H", rate, 4)
    dpis = struct.unpack_from("<6H", stage, 4)
    if (rate[0] != count or rate[1] >= count or rates != RATES[:count] or stage[0] != 6 or stage[1] >= 6
            or not all(50 <= d <= 26000 for d in dpis) or buttons[:3] != bytes((9, 5, 2))
            or buttons[4] != 9 or buttons[10] != 10):
        raise DeviceError("This mouse answers in a way I don't recognize, so I left it alone.")
    sides = []
    for at in (3, 9):
        function = struct.unpack_from("<I", buttons, at + 2)[0]
        sides.append(-1 if buttons[at] else 0 if function == 255
                     else function - 228 if 241 <= function <= 252 else -1)
    return Settings(f"{version[8]}.{version[14]:02d}", rates[rate[1]], rates, stage[1], dpis, tuple(sides))


class Mouse:
    def __init__(self, transport, relayed: bool = False):
        self.t, self.relayed = transport, relayed

    def _ask(self, packet: bytes, status: int) -> bytes:
        # The receiver first repeats the request (21 ..), then passes on the mouse's answer (01 ..).
        lead = 0x01 if self.relayed else 0x21
        head = bytes((lead, packet[2], packet[3], status))
        self.t.drain()
        self.t.write(packet)
        deadline = time.monotonic() + 1.0
        while (left := deadline - time.monotonic()) > 0:
            reply = self.t.read(left)
            if reply is None:
                break
            if len(reply) == 64 and reply[:4] == head:
                return reply[4:]
        raise DeviceError("The mouse did not answer. Move it to wake it up, then try again.")

    def load(self) -> Settings:
        got = {}
        for name, (group, command, *params) in QUERIES.items():
            got[name] = self._ask(frame(group, command, 1, *params), 0x11)
        return parse(got["version"], got["stage"], got["rate"], got["buttons"], self.relayed)

    def save(self, new: Settings) -> Settings:
        old = self.load()
        packets = []
        if new.rate != old.rate:
            if new.rate not in old.rates:
                raise ValueError("This connection does not have that polling rate.")
            packets.append(rate_packet(old.rates.index(new.rate), old.rates))
        if new.stage != old.stage:
            packets.append(stage_packet(new.stage, old.dpis))
        for which, (have, want) in enumerate(zip(old.buttons, new.buttons)):
            if have != want:
                packets.append(button_packet(which, want))
        if self.relayed and (new.stage != old.stage or new.buttons != old.buttons):
            raise ValueError("Over the receiver only the polling rate can change. Plug in the mouse's cable for the rest.")
        for packet in packets:
            self._ask(packet, 0x14)
        stored = self.load()
        if stored != replace(old, rate=new.rate, stage=new.stage, buttons=new.buttons):
            raise DeviceError("The mouse accepted the changes, but stored something different. Reload to see what it has.")
        return stored
