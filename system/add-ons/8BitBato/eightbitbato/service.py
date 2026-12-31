# SPDX-License-Identifier: GPL-3.0-or-later
"""One connection per action, shared by the window and the command line."""
from __future__ import annotations

from . import controllers, firmware, hidraw, options, padconfig, report, store
from .keyboard import Keyboard
from .mouse import Mouse


class Service:
    def __init__(self, demo=None):
        self.discover = demo.discover if demo else hidraw.discover
        self.controllers = demo.controllers if demo else controllers
        self.options = demo.options if demo else options
        self.report = demo.report if demo else report
        self.pads = demo.pads if demo else padconfig.discover
        self.updater = firmware.Updater(demo.usb if demo else firmware.Usb)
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

    def extras(self):
        return self._with("keyboard", lambda d: d.extras())

    def set_extras(self, knob, lock):
        return self._with("keyboard", lambda d: d.set_extras(knob, lock))

    # ---- settings stored on a controller
    def _pad(self, pad, action):
        transport = self._open(pad.path)
        try:
            return action(padconfig.Settings(transport, pad.product))
        finally:
            transport.close()

    def load_pad(self, pad):
        return self._pad(pad, lambda s: s.load())

    def save_pad(self, pad, new, expected):
        store.backup_pad(pad.product, bytes(expected.raw))
        return self._pad(pad, lambda s: s.save(new, expected))

    def restore_pad(self, pad, path):
        config = padconfig.Config(path.read_bytes())
        config.check()

        def action(settings):
            try:
                store.backup_pad(pad.product, bytes(settings.load().raw))
            except ValueError:
                pass  # what is on it now is damaged, so there is nothing to keep
            return settings.save(config)
        return self._pad(pad, action)
