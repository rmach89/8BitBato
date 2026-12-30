# SPDX-License-Identifier: GPL-3.0-or-later
"""One connection per action, shared by the window and the command line."""
from __future__ import annotations

from . import controllers, hidraw, options, store
from .keyboard import Keyboard
from .mouse import Mouse


class Service:
    def __init__(self, demo=None):
        self.discover = demo.discover if demo else hidraw.discover
        self.controllers = demo.controllers if demo else controllers
        self.options = demo.options if demo else options
        self._open = demo.open if demo else hidraw.Hidraw

    def _with(self, kind, action):
        found = hidraw.pick(kind, self.discover())
        if not found:
            raise hidraw.DeviceError(f"No 8BitDo Retro {kind} found. Connect it with its USB cable"
                                     + (" and set the switch on the keyboard to OFF." if kind == "keyboard" else "."))
        if kind == "keyboard" and found.link == "receiver":
            raise hidraw.DeviceError("The keyboard is on its wireless receiver, which cannot change settings. "
                                     "Plug in its USB cable and set the switch on the keyboard to OFF.")
        transport = self._open(found.path)
        try:
            return action(Keyboard(transport) if kind == "keyboard" else Mouse(transport, found.link == "receiver"))
        except (ValueError, IndexError) as exc:
            if isinstance(exc, IndexError):
                raise hidraw.DeviceError("The device sent an answer I don't understand.") from exc
            raise
        finally:
            transport.close()

    def load(self, kind):
        return self._with(kind, lambda d: d.load())

    def save_keyboard(self, new, expected):
        def action(keyboard):
            store.backup(expected)
            return keyboard.save(new, expected)
        return self._with("keyboard", action)

    def erase_keyboard(self):
        def action(keyboard):
            store.backup(keyboard.load())
            return keyboard.erase()
        return self._with("keyboard", action)

    def save_mouse(self, new):
        return self._with("mouse", lambda m: m.save(new))
