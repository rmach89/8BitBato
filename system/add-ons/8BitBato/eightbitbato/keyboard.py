# SPDX-License-Identifier: GPL-3.0-or-later
# Based on device.py of timoteuszelle/retro-keys (GPL-3.0-or-later).
"""Reads and writes the profile stored on the keyboard (USB cable, mode switch OFF)."""
from __future__ import annotations

import time

from . import protocol as p
from .hidraw import DeviceError

OUT, IN = 0x52, 0x54
MAX_PAGES = 16  # more than any real answer; stops a confused device from looping us


def normal(profile: p.Profile) -> p.Profile:
    """Without entries that change nothing, for comparing what was asked with what was stored."""
    return p.Profile(profile.name, {s: b for s, b in profile.bindings.items()
                                    if b.kind != "off" and not p.is_default(s, b)})


class Keyboard:
    def __init__(self, transport):
        self.t = transport

    def _write(self, payload: bytes) -> None:
        if not payload or len(payload) > 32:
            raise p.ProfileError("A message must be 1 to 32 bytes.")
        self.t.write(bytes((OUT,)) + payload.ljust(32, b"\0"))

    def _expect(self, kind: int, timeout: float = 1.0) -> bytes:
        deadline = time.monotonic() + timeout
        while (left := deadline - time.monotonic()) > 0:
            data = self.t.read(left)
            if data is None:
                break
            if len(data) != 33 or data[0] != IN:
                continue
            if data[1] == 0xE4 and data[2] != 0x08:
                raise DeviceError(f"The keyboard refused a message (code {data[2]:02x}).")
            if data[1] == kind:
                return data
        raise DeviceError("The keyboard did not answer. Use its USB cable and set the switch on the keyboard to OFF.")

    def _quiet(self) -> None:
        self.t.drain()
        self._write(p.quiet_packet())
        try:
            self._expect(0xE4, 0.4)
        except DeviceError:
            pass  # some units answer this one differently; the reads below tell if it is there

    def _pages(self, command: int) -> list[bytes]:
        self._write(bytes((command,)))
        pages = [self._expect(command)]
        while p.more_follows(pages[-1]):
            if len(pages) >= MAX_PAGES:
                raise DeviceError("The keyboard's answer did not end.")
            pages.append(self._expect(command))
        return pages

    def _macro(self, source: int) -> p.Binding:
        self._write(bytes((0x84, source)))
        got, name = p.parse_macro_name(self._expect(0x84))
        if got != source:
            raise DeviceError("The keyboard answered about a different key.")
        self._write(bytes((0x86, source)))
        pieces = [self._expect(0x86)]
        while p.take_macro_piece(pieces[-1])[2]:
            if len(pieces) >= 40:
                raise DeviceError("The keyboard's answer did not end.")
            pieces.append(self._expect(0x86))
        repeats, events = p.parse_macro_body(p.assemble_macro(pieces))
        return p.Binding("macro", macro_name=name, repeats=repeats, events=events)

    def load(self) -> p.Profile:
        self._quiet()
        self._write(bytes((0x80,)))
        profile = p.Profile(p.parse_name(self._expect(0x80)))
        for source in [s for page in self._pages(0x81) for s in p.parse_key_list(page)]:
            self._write(bytes((0x83, source)))
            got, kind, a, b = p.parse_key(self._expect(0x83))
            if got != source:
                raise DeviceError("The keyboard answered about a different key.")
            if kind == p.KEY_TYPE:
                binding = p.Binding("key", mod=a, usage=b) if a or b else p.Binding("off")
            elif kind == p.MEDIA_TYPE:
                binding = p.Binding("media", usage=a | b << 8)
            else:
                binding = p.Binding("opaque", mod=a, usage=b, type_code=kind)
            if not p.is_default(source, binding):
                profile.bindings[source] = binding
        for source in [s for page in self._pages(0x82) for s in p.parse_macro_sources(page)]:
            profile.bindings[source] = self._macro(source)
        return profile

    def save(self, new: p.Profile, expected: p.Profile | None = None) -> p.Profile:
        """Write only what differs, read it all back, and say so if it does not match.

        ``expected`` is what the caller last read. If the keyboard holds
        something else by now, nothing is written.
        """
        old = self.load()
        if expected is not None and old != expected:
            raise p.ProfileError("The keyboard's profile changed since it was read. Reload it first.")
        ops = p.plan_writes(old, new)
        for payload, ack in ops:
            self._write(payload)
            if ack:
                self._expect(0xE4)
        stored = self.load()
        if normal(stored) != normal(new):
            raise DeviceError("The keyboard accepted the changes, but stored something different. "
                              "Reload to see what it has now; a backup was saved first.")
        return stored

    def erase(self) -> p.Profile:
        self._quiet()
        self._write(p.erase_packet())
        self._expect(0xE4)
        return self.load()
