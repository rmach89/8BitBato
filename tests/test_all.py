# SPDX-License-Identifier: GPL-3.0-or-later
"""python3 -m unittest discover -s tests     (window tests need pygame)"""
import io
import json
import os
import random
import sys
import struct
import tempfile
import threading
import time
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

DATA = tempfile.TemporaryDirectory()
os.environ["EIGHTBITBATO_DATA"] = DATA.name
os.environ["SDL_VIDEODRIVER"] = "dummy"
sys.path.insert(0, str(Path(__file__).parent.parent / "system/add-ons/8BitBato"))
from eightbitbato import __version__, cli, report, firmware, hidraw, padconfig as pc, keys as k, options, protocol as p, sim, store, xone  # noqa: E402
from eightbitbato.keyboard import Keyboard  # noqa: E402
from eightbitbato.mouse import Mouse  # noqa: E402
from eightbitbato.service import Service  # noqa: E402

try:
    import pygame
except ImportError:
    pygame = None


def sent(device):
    return [x.rstrip(b"\0").hex(" ") for x in device.sent]


class Packets(unittest.TestCase):
    """Against bytes recorded from real keyboards by the upstream projects."""

    def test_recorded_writes(self):
        self.assertEqual(p.name_packet("Omarchy").hex(), "700e00004f006d00610072006300680079")
        self.assertEqual(p.key_packet(0x6C, 0, 0x68).hex(), "fa030c00aa09716c070068")
        self.assertEqual(p.reset_packet(0x47).hex(), "fa030c00aa097147070047")
        self.assertEqual(p.media_packet(0x47, 0xE9).hex(), "fa030c00aa0971470ce900")

    def test_reset_uses_what_a_modifier_sends(self):
        # Position 0x65 is Left Shift, but usage 0x65 is Menu
        self.assertEqual(p.reset_packet(0x65).hex(), "fa030c00aa09716507e100")

    def test_recorded_macro(self):
        pages = [bytes.fromhex("5486700100001a0102000c0f0a000f0b000f0c000f0d000f0e000f0f000f10000f"),
                 bytes.fromhex("548670001a000e11000f12000f13000f14000f1500000000000000000000000000")]
        repeats, events = p.parse_macro_body(p.assemble_macro(pages))
        self.assertEqual((repeats, [e.arg for e in events]), (2, list(range(10, 22))))
        self.assertEqual([x[:6].hex() for x, _ in p.macro_body_packets(0x70, p.macro_body(repeats, events))],
                         ["76700100001a", "7670001a000e"])

    def test_refusals(self):
        full = p.Profile("x", {4: p.Binding("key", usage=5)})
        with self.assertRaises(p.ProfileError):  # an empty name would erase the keyboard
            p.plan_writes(full, p.Profile("", dict(full.bindings)))
        for source, bad in ((4, p.Binding("key", mod=5, usage=6)), (4, p.Binding("key")), (0xF0, p.Binding("off")),
                            (4, p.Binding("opaque", type_code=1)), (4, p.Binding("macro"))):
            with self.assertRaises(p.ProfileError):
                p.plan_writes(p.Profile("x"), p.Profile("x", {source: bad}))


class KeyboardTests(unittest.TestCase):
    def test_random_profiles_round_trip(self):
        rng = random.Random(1)
        usages = [u for u in k.USAGE_LONG if not k.is_modifier(u)]

        def binding():
            kind = rng.choice(("key", "key", "media", "macro"))
            if kind == "key":
                return p.Binding("key", mod=rng.choice([0, *k.MODIFIER_CODES]), usage=rng.choice(usages))
            if kind == "media":
                return p.Binding("media", usage=rng.choice(list(k.MEDIA_LONG)))
            return p.Binding("macro", macro_name="m" * rng.randint(0, 14), repeats=rng.randint(1, 99), events=tuple(
                p.MacroEvent(rng.choice((p.DOWN, p.UP)), rng.choice(usages)) for _ in range(rng.randint(1, 200))))
        device = sim.SimKeyboard()
        keyboard = Keyboard(device)
        for n in range(60):
            sources = rng.sample(sorted(k.SOURCE_TITLES), rng.choice((0, 3, 40, 95)))
            new = p.Profile(f"P{n}", {s: b for s in sources if not p.is_default(s, b := binding())})
            while sum(b.kind == "macro" for b in new.bindings.values()) > 7:
                new.bindings.pop(next(s for s, b in new.bindings.items() if b.kind == "macro"))
            self.assertEqual(keyboard.save(new), new)
            self.assertEqual(store.from_json(json.loads(json.dumps(store.to_json(new)))), new)

    def test_nothing_changed_writes_nothing(self):
        device = sim.SimKeyboard("A", {0x6C: bytes((7, 0, 0x68))})
        keyboard = Keyboard(device)
        profile = keyboard.load()
        device.sent.clear()
        keyboard.save(profile)
        self.assertFalse([x for x in sent(device) if x[3:5] in ("70", "74", "77", "fa")])

    def test_removing_a_macro_revives_the_key(self):
        device = sim.SimKeyboard()
        keyboard = Keyboard(device)
        keyboard.save(p.Profile("A", {0x3E: p.Binding("macro", events=(p.MacroEvent(p.DOWN, 4), p.MacroEvent(p.UP, 4)))}))
        self.assertEqual(device.slots[0x3E], bytes((7, 0, 0)))
        keyboard.save(p.Profile("A"))
        self.assertEqual((device.slots, device.macros), ({}, {}))

    def test_changed_meanwhile_is_not_overwritten(self):
        device = sim.SimKeyboard("A")
        with self.assertRaises(p.ProfileError):
            Keyboard(device).save(p.Profile("B"), expected=p.Profile("C"))
        self.assertEqual(device.name.decode("utf-16-be"), "A")

    def test_silent_or_lying_keyboard_is_an_error(self):
        device = sim.SimKeyboard("A")
        device.silent = True
        with self.assertRaises(hidraw.DeviceError):
            Keyboard(device).load()

        class Forgets(sim.SimKeyboard):
            def write(self, packet):
                before = dict(self.slots)
                super().write(packet)
                self.slots = before
        with self.assertRaises(hidraw.DeviceError):
            Keyboard(Forgets("A")).save(p.Profile("A", {4: p.Binding("key", usage=5)}))

    def test_unknown_mapping_is_kept(self):
        device = sim.SimKeyboard("A", {0x47: bytes((1, 0, 0, 0, 1, 0))})  # a mouse wheel step
        profile = Keyboard(device).load()
        self.assertEqual(profile.bindings[0x47].kind, "opaque")
        profile.bindings[4] = p.Binding("key", usage=5)
        Keyboard(device).save(profile)
        self.assertEqual(device.slots[0x47], bytes((1, 0, 0, 0, 1, 0)))

    def test_mouse_click(self):
        device = sim.SimKeyboard("A")
        wanted = p.Profile("A", {4: store.target_in("right click")})
        self.assertEqual(Keyboard(device).save(wanted), wanted)
        self.assertEqual(device.slots[4], bytes((1, 2, 0, 0, 0, 0)))
        self.assertIn("fa 03 0c 00 aa 09 71 04 01 02", " ".join(sent(device)))
        self.assertEqual(store.from_json(json.loads(json.dumps(store.to_json(wanted)))), wanted)

    def test_knob_and_lock(self):
        device = sim.SimKeyboard("A")
        self.assertEqual(Keyboard(device).extras(), (2, 0))
        self.assertEqual(Keyboard(device).set_extras(0, 5), (0, 5))
        self.assertEqual((device.knob, device.lock), (0, 5))
        with self.assertRaises(ValueError):
            Keyboard(device).set_extras(6, 0)


class MouseTests(unittest.TestCase):
    def test_recorded_packets(self):
        from eightbitbato import mouse as m
        self.assertEqual(m.rate_packet(3, m.RATES)[1:23].hex(" "),
                         "01 06 0d 04 06 03 00 00 00 00 fa 00 f4 01 e8 03 d0 07 a0 0f 40 1f")
        self.assertEqual(m.rate_packet(2, m.RATES[:5])[1:23].hex(" "),
                         "01 06 0d 04 05 02 00 00 00 00 fa 00 f4 01 e8 03 d0 07 a0 0f 00 00")
        self.assertEqual(m.stage_packet(0, (800, 1200, 1600, 2400, 3200, 6400))[1:9].hex(" "), "01 06 12 04 06 00 20 03")

    def test_cable(self):
        from dataclasses import replace
        mouse = Mouse(sim.SimMouse())
        s = mouse.load()
        self.assertEqual((s.version, s.rate, s.dpis[s.stage], s.buttons), ("10.14", 1000, 1200, (15, 16)))
        self.assertEqual(mouse.save(replace(s, rate=8000, stage=5, buttons=(13, 24))),
                         replace(s, rate=8000, stage=5, buttons=(13, 24)))

    def test_receiver(self):
        from dataclasses import replace
        mouse = Mouse(sim.SimMouse(relayed=True), True)
        s = mouse.load()
        self.assertEqual(s.rate, 500)
        self.assertEqual(mouse.save(replace(s, rate=4000)).rate, 4000)
        with self.assertRaises(ValueError):
            mouse.save(replace(s, rate=4000, stage=5))
        with self.assertRaises(hidraw.DeviceError):
            Mouse(sim.SimMouse(True, asleep=True), True).load()


class PadSettings(unittest.TestCase):
    def test_documented_messages(self):
        device = sim.SimPad(False)
        pc.Settings(device, "6003").load()
        self.assertEqual(device.sent[0][:19].hex(" "), "81 3e 04 02 00 00 00 2d 00 00 00 74 06 00 00 00 00 00 00")
        self.assertEqual(len(device.sent), 2 * 37)
        self.assertEqual(pc.crc16(b"123456789"), 0x4B37)

    def test_change_everything(self):
        for product in ("6003", "6006"):
            device = sim.SimPad(product == "6006")
            settings = pc.Settings(device, product)
            old = settings.load()
            new = old.clone()
            new.set_button(1, "P2", "Turbo")
            new.set_button(1, "A", "B")
            new.set_rumble(1, 0, 0.4)
            new.set_range(1, pc.STICKS, 0, 20)
            new.set_range(1, pc.TRIGGERS, 3, 200)
            new.flip(1, pc.SWITCHES["Swap the sticks"])
            stored = settings.save(new, old)
            self.assertEqual((stored.button(1, "P2"), stored.button(1, "A"), stored.button(1, "X")), ("Turbo", "B", "X"))
            self.assertEqual((stored.ranges(pc.STICKS, 1), stored.ranges(pc.TRIGGERS, 1)), ([20, 128, 0, 128], [77, 255, 77, 200]))
            self.assertAlmostEqual(stored.rumble(1)[0], 0.4, 5)
            self.assertEqual((stored.switches(1), stored.switches(0)), (16, 0))
            self.assertEqual(device.raw, new.raw)
            self.assertEqual(old.raw[pc.MACROS:], stored.raw[pc.MACROS:])

    def test_ranges_never_cross(self):
        config = pc.Config(sim.SimPad().raw)
        for value in (-50, 0, 120, 500):
            for which in range(4):
                for section in (pc.STICKS, pc.TRIGGERS):
                    config.set_range(0, section, which, value)
                    config.check()

    def test_unknown_record_is_left_alone(self):
        for at, value in ((0, 7), (16, 9), (pc.MAPS + 4, 3), (pc.RUMBLE + 7, 0x7F), (pc.STICKS + 5, 200)):
            device = sim.SimPad()
            device.raw[at] = value
            with self.assertRaises(ValueError):
                pc.Settings(device, "6006").load()

    def test_bad_store_is_undone(self):
        class Wrong(sim.SimPad):
            bad = True

            def write(self, packet):
                super().write(packet)
                if packet[3] == pc.COMMIT and self.bad:
                    self.bad, self.raw[300] = False, self.raw[300] ^ 1
        device = Wrong()
        settings = pc.Settings(device, "6006")
        old = settings.load()
        new = old.clone()
        new.flip(0, 4)
        with self.assertRaisesRegex(hidraw.DeviceError, "put back"):
            settings.save(new, old)
        self.assertEqual(device.raw, old.raw)

    def test_half_written_then_restored(self):
        demo = sim.Demo()
        service, device = Service(demo), demo.devices["pad"]
        pad = service.pads()[0]
        old = service.load_pad(pad)
        new = old.clone()
        new.reset(2)
        device.writes_left = 5
        with self.assertRaisesRegex(hidraw.DeviceError, "restore the backup"):
            service.save_pad(pad, new, old)
        device.writes_left = None
        device.raw[16] = 99  # and even unreadable
        service.restore_pad(pad, store.pad_backups(pad.product)[-1])
        self.assertEqual(device.raw, old.raw)


class Firmware(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.usb = sim.SimUsb(folder.name)
        self.updater = firmware.Updater(self.usb)

    def go(self, action, *args):
        action(*args)
        deadline = time.monotonic() + 10
        while self.updater.busy and time.monotonic() < deadline:
            time.sleep(0.005)
        self.assertFalse(self.updater.busy)

    def test_update(self):
        self.go(self.updater.look)
        self.later()
        self.go(self.updater.update, self.updater.pads[0])
        self.assertFalse(self.updater.failed, self.updater.message)
        boot = self.usb.boot
        self.assertEqual(b"".join(h + bytes(c) for h, c in boot.parts), self.usb.blob)
        self.assertEqual((boot.done, boot.closed), (2, True))
        self.assertIsNone(self.updater.pending())

    def test_wrong_controller_is_not_touched(self):
        self.go(self.updater.look)
        self.usb.boot = sim.SimBoot(201)
        self.usb.ready.set()
        # another one was in update mode from the start
        self.go(self.updater.update, self.updater.pads[0])
        self.assertTrue(self.updater.failed)
        self.assertEqual(self.usb.boot.parts, [])

    def later(self):
        self.usb.arrives = 3  # the first look must still find nothing

    def test_other_version_or_port(self):
        self.go(self.updater.look)
        self.usb.boot = sim.SimBoot(201)
        self.later()
        self.go(self.updater.update, self.updater.pads[0])
        self.assertIn("same controller", self.updater.message)
        self.usb.ready.clear()
        self.usb.boot_port, self.usb.patience = "3-1", 0.2
        self.later()
        self.go(self.updater.update, firmware.Connected("1-2", firmware.RELEASES[0], 600))
        self.assertIn("Nothing was changed", self.updater.message)
        self.assertEqual(self.usb.boot.parts, [])

    def test_cut_off_then_finished(self):
        self.go(self.updater.look)
        self.usb.boot = sim.SimBoot(600)
        self.usb.boot.dies_after = 40
        self.later()
        self.go(self.updater.update, self.updater.pads[0])
        self.assertTrue(self.updater.failed)
        self.assertEqual(self.usb.boot.closed, False)
        self.updater = firmware.Updater(self.usb)  # the app was closed too
        self.assertEqual(self.updater.pending().model, "SN30 Pro+")
        self.usb.boot = sim.SimBoot(600)
        self.go(self.updater.resume)
        self.assertEqual((self.updater.failed, self.usb.boot.done), (False, 2))
        self.assertIsNone(self.updater.pending())

    def test_nothing_newer_and_refusals(self):
        self.go(self.updater.look)
        self.go(self.updater.update, self.updater.pads[1])
        self.assertTrue(self.updater.failed)
        self.assertIsNone(self.usb.boot)
        for blob in (b"\0" * 28, struct.pack("<7I", 1, 2, 100, 0, 0, 0, 0) + b"x"):
            with self.assertRaises(ValueError):
                firmware.images(blob)

    def test_download_is_checked(self):
        with tempfile.TemporaryDirectory() as folder:
            release = firmware.RELEASES[1]
            path = Path(folder, release.path)
            path.parent.mkdir(parents=True)
            path.write_bytes(b"something else")
            with mock.patch.object(firmware, "FILES", Path(folder).as_uri() + "/"), self.assertRaisesRegex(OSError, "expected"):
                firmware.fetch(release)

    def test_finds_only_known_bootloaders(self):
        with tempfile.TemporaryDirectory() as folder:
            for port, vendor, product, maker in (("1-1", "2dc8", "5750", "x"), ("1-2", "0483", "5750", "8BitDo"),
                                                 ("1-3", "0483", "5750", "STMicroelectronics"), ("1-4", "2dc8", "6002", "8BitDo")):
                device = Path(folder, port)
                device.mkdir()
                for name, value in (("idVendor", vendor), ("idProduct", product), ("manufacturer", maker)):
                    (device / name).write_text(value + "\n")
            self.assertEqual(firmware.in_update_mode(Path(folder)), ["1-1", "1-2"])
            found = firmware.connected(Path(folder))
            self.assertEqual([(c.port, c.release.model, c.version) for c in found], [("1-4", "SN30 Pro+", 0)])


class Finding(unittest.TestCase):
    def test_only_the_settings_interface(self):
        good = bytes.fromhex("058c0901a10185b18552" "8554")
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "class").mkdir()

            def add(n, product, interface, descriptor):
                hid = root / f"usb/1-1:1.{interface}" / f"0003:2DC8:{product}.000{n}"
                hid.mkdir(parents=True)
                (hid.parent / "bInterfaceNumber").write_text(f"0{interface}\n")
                (hid / "report_descriptor").write_bytes(descriptor)
                (root / f"class/hidraw{n}").mkdir()
                (root / f"class/hidraw{n}/device").symlink_to(hid)
            add(0, "5200", 0, good)
            add(1, "5200", 2, good)
            add(2, "3106", 2, good)
            add(3, "5209", 2, b"\x05\x01")
            add(4, "5201", 2, good)
            found = hidraw.discover(root / "class")
        self.assertEqual([f.path for f in found], ["/dev/hidraw1", "/dev/hidraw4"])
        self.assertEqual(hidraw.pick("keyboard", found).link, "cable")


class Files(unittest.TestCase):
    def test_bad_files(self):
        for bad in ([], {}, {"format": 1, "name": "x", "keys": {"0x04": {}}}, {"format": 1, "name": 5, "keys": {}},
                    {"format": 1, "name": "x", "keys": {"0x04": {"sends": "nope"}}},
                    {"format": 1, "name": "x", "keys": {"zz": {"off": True}}},
                    {"format": 1, "name": "much too long a name", "keys": {}}):
            with self.assertRaises(ValueError, msg=bad):
                store.from_json(bad)

    def test_backups_are_limited(self):
        for _ in range(store.KEEP_BACKUPS + 5):
            store.backup(p.Profile("x"))
        self.assertEqual(len(store.backups()), store.KEEP_BACKUPS)

    def test_command_line(self):
        demo = sim.Demo()
        out = io.StringIO()
        with redirect_stdout(out), redirect_stderr(out):
            cli.run(["map", "Jack A A", "F13"], Service(demo))
            cli.run(["macro", "f5", "copy", "ctrl+c", "delay:50", "--repeat", "2"], Service(demo))
            cli.run(["name", "Mine"], Service(demo))
            path = str(Path(DATA.name) / "x.json")
            cli.run(["save", path], Service(demo))
            cli.run(["erase", "--yes"], Service(demo))
            self.assertEqual(Service(demo).load("keyboard"), p.Profile())
            cli.run(["load", path], Service(demo))
        got = Service(demo).load("keyboard")
        self.assertEqual((got.name, got.bindings[0x74].usage, got.bindings[0x3E].repeats), ("Mine", 0x68, 2))


class Options(unittest.TestCase):
    def test_versions(self):
        self.assertTrue(options.newer("0.10.0") and options.newer("99"))
        self.assertFalse(options.newer(__version__) or options.newer("0.2.9"))
        installer = (Path(__file__).parent.parent / "install.sh").read_text()
        self.assertIn(f'\nVERSION="{__version__}"', installer)  # the update check reads this one

    def test_ports_switch(self):
        with tempfile.TemporaryDirectory() as root, \
                mock.patch.object(options, "PORT", Path(root) / "roms/ports/8BitBato.sh"), \
                mock.patch.object(options, "PORTS_OFF", Path(root) / "configs/ports-off"):
            options.set_ports(True)
            self.assertTrue(options.PORT.is_symlink() and options.PORT.is_file() and options.ports_on())
            options.set_ports(False)
            options.set_ports(False)
            self.assertFalse(options.PORT.exists() or options.ports_on())
            options.set_ports(True)
            self.assertTrue(options.PORT.is_file() and options.ports_on())


class XboxDriver(unittest.TestCase):
    """prefer_xone on a pretend /sys."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.usb, self.refuse, self.log = Path(folder.name), False, []
        for patch in (mock.patch.object(xone, "USB", folder.name), mock.patch.object(xone, "ROOT", "x"),
                      mock.patch.object(xone, "_gave_up", set())):
            patch.start()
            self.addCleanup(patch.stop)
        for driver in ("xpad", "xone-wired"):
            (self.usb / "drivers" / driver).mkdir(parents=True)

    def plug(self, name, vid, sub, proto, driver):
        (self.usb / "devices" / name).mkdir(parents=True)
        (self.usb / "devices" / name / "idVendor").write_text(vid + "\n")
        interface = self.usb / "devices" / f"{name}:1.0"
        interface.mkdir()
        for what, value in (("Class", "ff"), ("SubClass", sub), ("Protocol", proto), ("Number", "00")):
            (interface / f"bInterface{what}").write_text(value + "\n")
        (interface / "driver").symlink_to(self.usb / "drivers" / driver)

    def write(self, path, name):
        driver, what = path.split("/")[-2:]
        self.log.append((driver, what))
        link = self.usb / "devices" / name / "driver"
        if what == "unbind":
            link.unlink()
        elif self.refuse and driver == "xone-wired":
            raise OSError("refused")
        else:
            link.symlink_to(self.usb / "drivers" / driver)

    def test_moves_only_8bitdo_xbox_one_pads(self):
        self.plug("1-1", "2dc8", "47", "d0", "xpad")
        self.plug("1-2", "2dc8", "5d", "01", "xpad")
        self.plug("1-3", "045e", "47", "d0", "xpad")
        self.plug("1-4", "2dc8", "47", "d0", "xone-wired")
        self.assertEqual(xone.prefer_xone(self.write), ["1-1:1.0"])
        self.assertEqual(xone._driver("1-1:1.0"), "xone-wired")
        self.assertEqual(xone.prefer_xone(self.write), [])

    def test_puts_the_old_driver_back(self):
        self.plug("1-5", "2dc8", "47", "d0", "xpad")
        self.refuse = True
        self.assertEqual(xone.prefer_xone(self.write), [])
        self.assertEqual(xone._driver("1-5:1.0"), "xpad")
        tried = len(self.log)
        xone.prefer_xone(self.write)
        self.assertEqual(len(self.log), tried)


class Reports(unittest.TestCase):
    def serve(self, code, body):
        from http.server import BaseHTTPRequestHandler, HTTPServer
        seen = []

        class Relay(BaseHTTPRequestHandler):
            def do_GET(self):
                seen.append((self.path, self.headers["X-8BitBato"], self.rfile.read(int(self.headers["Content-Length"] or 0))))
                self.send_response(code)
                self.end_headers()
                self.wfile.write(body)
            do_POST = do_GET

            def log_message(self, *_):
                pass
        server = HTTPServer(("127.0.0.1", 0), Relay)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        patch = mock.patch.object(report, "RELAY", f"http://127.0.0.1:{server.server_port}/")
        patch.start()
        self.addCleanup(patch.stop)
        return seen

    def test_ready_only_when_the_relay_says_so(self):
        self.serve(200, b'{"ready":true}')
        report.check()
        for code, body in ((200, b"PS5 on Batocera log relay.\n"), (200, b'{"ready":false}'), (404, b""), (200, b"[]")):
            self.serve(code, body)
            with self.assertRaises(report.NotReady):
                report.check()

    def test_send(self):
        seen = self.serve(200, b'{"number":1,"url":"https://example.org/1"}')
        self.assertEqual(report.send({"what": "x"}), "https://example.org/1")
        self.assertEqual(seen, [("/", "log-1", b'{"what": "x"}')])
        self.serve(429, b'{"error":"Only 5 logs a day."}')
        with self.assertRaisesRegex(OSError, "not sent. Only 5 logs a day"):
            report.send({})

    def test_nothing_personal(self):
        with tempfile.TemporaryDirectory() as folder:
            crash = Path(folder) / "crash.log"
            with mock.patch.object(report, "CRASH", crash), mock.patch.object(report.controllers, "report_text", return_value=(
                    "Pro 2 at E4:17:D8:01:02:03 dev_E4_17_D8_01_02_03 192.168.1.20\r\nVendor=2dc8 Product=6006")):
                try:
                    raise ValueError("password=hunter2")
                except ValueError:
                    report.crashed()
                found = report.gather("Mouse", "  mail me@example.org \0 now ")
        text = report.preview(found)
        for secret in ("17", "192.168", "hunter2", "me@example", "\0", "\r", os.uname().nodename):
            self.assertNotIn(secret, text.replace(os.uname().release, ""))
        self.assertIn("Product=6006", text)
        self.assertIn("ValueError", text)
        self.assertEqual(found["summary"], "Mouse: mail [email] now")
        for value in (found["what"], found["system"], *(log["text"] for log in found["logs"])):
            self.assertIn(value, text)


@unittest.skipUnless(pygame, "pygame is not installed")
class Window(unittest.TestCase):
    def setUp(self):
        from eightbitbato import ui
        self.ui, self.demo = ui, sim.Demo()
        self.app = ui.App(Service(self.demo), (1280, 720))

    def key(self, code, kind=None, scancode=0, text=""):
        self.app.handle(pygame.event.Event(kind or pygame.KEYDOWN, key=code, scancode=scancode, unicode=text))

    def choose(self, text):
        screen = self.app.stack[-1]
        screen.focus = next(i for i, b in enumerate(screen.items) if b.text.startswith(text))
        self.key(pygame.K_RETURN)
        self.app.draw()

    def test_map_and_write(self):
        self.app.stack[0].focus = next(i for i, b in enumerate(self.app.stack[0].items) if b.tag == 0x74)
        self.key(pygame.K_RETURN)
        self.choose("Press the key")
        self.key(0, scancode=0xE0)
        self.key(0, scancode=0x06)
        self.choose("Write to keyboard (1)")
        self.assertEqual(self.demo.devices["keyboard"].slots, {0x74: bytes((7, 0xE0, 6))})
        self.assertEqual(self.app.changes(), [])

    def test_joystick(self):
        slots = self.demo.devices["keyboard"].slots
        self.choose("Joystick")
        self.choose("W A S D")
        self.choose("Write to keyboard (4)")
        self.assertEqual({s: v[2] for s, v in slots.items()}, {0x6F: 0x1A, 0x70: 0x16, 0x6E: 0x04, 0x71: 0x07})
        self.choose("Joystick")
        self.choose("Arrow keys")
        self.choose("Joystick")
        self.choose("Swap left and right")
        self.choose("Write to keyboard (4)")
        self.assertEqual({s: v[2] for s, v in slots.items()}, {0x6F: 0x52, 0x70: 0x51, 0x6E: 0x4F, 0x71: 0x50})

    def test_record_macro(self):
        self.app.push(self.ui.KeyScreen(self.app, 0x6D))
        self.choose("Macro")
        self.choose("Record")
        self.key(0, scancode=0xE1)
        self.key(0, scancode=4)
        self.key(0, pygame.KEYUP, 4)
        self.app.stack[-1].stop()  # Shift is still held
        self.choose("Use this macro")
        actions = [(e.action, e.arg) for e in self.app.profile.bindings[0x6D].events if e.action != p.DELAY]
        self.assertEqual(actions, [(p.MOD_DOWN, 0xE1), (p.DOWN, 4), (p.UP, 4), (p.MOD_UP, 0xE1)])

    def test_recording_never_overflows(self):
        self.app.push(self.ui.MacroScreen(self.app, self.ui.KeyScreen(self.app, 0x6D), None))
        self.choose("Record")
        for i in range(400):
            self.key(0, scancode=0x04 + i % 20)
            if i % 3 == 0:
                self.key(0, pygame.KEYUP, 0x04 + i % 20)
        screen = self.app.stack[-1]
        self.assertFalse(screen.recording)
        p.macro_body(1, screen.events)

    def test_every_button_can_be_reached_with_the_dpad(self):
        a = self.app
        screens = [self.ui.KeyScreen(a, 4), self.ui.JoystickScreen(a), self.ui.PickScreen(a, None), self.ui.NameScreen(a), self.ui.ProfilesScreen(a),
                   self.ui.ExtrasScreen(a), self.ui.PadScreen(a), self.ui.TellScreen(a),
                   self.ui.SendScreen(a, self.demo.report.gather("Mouse", "x"))]
        screens[-2].checked(None, None)
        for page in self.ui.PadScreen.pages[1:]:
            screens.append(self.ui.PadScreen(a))
            screens[-1].page = page
        screens.append(self.ui.FunctionScreen(a, screens[-1], "A"))
        for push in [None, *screens, "mouse", "controllers", "settings"]:
            if isinstance(push, str):
                a.home()
                a.tab(push)
            elif push:
                a.home()
                a.push(push)
            screen = a.stack[-1]
            seen, todo = set(), [screen.focus]
            while todo:
                at = todo.pop()
                if at in seen:
                    continue
                seen.add(at)
                for way in ((0, 1), (0, -1), (1, 0), (-1, 0)):
                    screen.focus = at
                    a.move(*way)
                    todo.append(screen.focus)
            missed = [b.text for i, b in enumerate(screen.items) if i not in seen]
            self.assertEqual(missed, [], type(screen).__name__)

    def test_controllers(self):
        self.app.tab("controllers")
        self.choose("Fix now")
        self.choose("OK")
        self.choose("Replace my own mapping")
        self.choose("Replace")
        self.choose("OK")
        self.assertEqual({action for _m, action, _r in self.app.stack[0].rows}, {"ok"})
        self.choose("Fix by itself: on")
        self.choose("Fix by itself: off")
        self.choose("Bluetooth pairing help: off")
        self.choose("Turn on")
        self.choose("Bluetooth pairing help: on")

    def wait(self):
        deadline = time.monotonic() + 10
        while self.app.service.updater.busy and time.monotonic() < deadline:
            self.app.step()
            time.sleep(0.005)  # like the real window; without it the update's thread hardly gets a turn
        self.app.step()

    def test_controller_settings(self):
        self.app.tab("controllers")
        self.choose("Buttons, sticks")
        self.choose("Profile 2")
        self.choose("P2")
        self.choose("Screenshot")
        self.choose("Vibration and")
        self.choose("-")
        self.choose("Swap L2 and R2")
        self.choose("Sticks and")
        self.choose("+")
        self.choose("Back")
        self.choose("Cancel")
        self.choose("Write to controller")
        stored = pc.Config(self.demo.devices["pad"].raw)
        self.assertEqual((stored.button(1, "P2"), stored.switches(1), stored.ranges(pc.STICKS, 1)[0]), ("Screenshot", 128, 6))
        self.assertAlmostEqual(stored.rumble(1)[0], 0.8, 5)
        self.choose("Backups")
        self.app.stack[-1].focus = len(self.app.stack[-1].items) - 1
        self.key(pygame.K_RETURN)
        self.choose("Put it back")
        self.choose("Back")
        self.assertEqual(len(self.app.stack), 1)

    def test_firmware(self):
        self.app.tab("controllers")
        self.choose("Firmware")
        self.wait()
        self.choose("Update to 6.02")
        self.demo.usb.arrives = 3
        self.choose("Update")
        self.wait()
        self.assertEqual(self.demo.usb.boot.done, 2)
        self.assertIn("now has firmware 6.02", self.app.service.updater.message)

    def test_knob(self):
        self.choose("Knob and")
        self.choose("5")
        self.choose("Alt+F4")
        self.assertEqual((self.demo.devices["keyboard"].knob, self.demo.devices["keyboard"].lock), (5, 4))

    def test_settings_and_updates(self):
        o = self.demo.options
        self.app.tab("settings")
        self.choose("Show in Ports: on")
        self.assertFalse(o.ports)
        self.choose("Check for updates")
        for thread in threading.enumerate():
            if thread is not threading.current_thread():
                thread.join(5)
        self.app.step()
        self.assertIn("newest", self.app.update_status)
        o.store = "SBUA"  # a store's copy only says so
        self.app.answer = ("9.0", "", False)
        self.app.step()
        self.assertIn("Update it in SBUA", self.app.note)
        self.choose("Check for updates")
        o.store, self.app.answer = "", ("9.0", "", False)
        self.app.step()
        self.choose("Update")
        self.assertTrue(o.updated and self.app.restart and not self.app.running)

    def settle(self):
        for thread in threading.enumerate():
            if thread is not threading.current_thread():
                thread.join(5)
        self.app.step()

    def test_send_to_the_developer(self):
        relay = self.demo.report
        self.app.tab("settings")
        relay.problem = report.NotReady("Sending isn't available yet.")
        self.choose("Send to")
        self.settle()
        self.assertEqual([b.text for b in self.app.stack[-1].items], ["Back"])
        self.choose("Back")
        relay.problem = None
        self.choose("Send to")
        self.settle()
        self.choose("Controller")
        for letter in "The stick":
            self.key(0, text=letter)
        self.choose("s")
        self.choose("Next")
        screen = self.app.stack[-1]
        shown = "".join(screen.lines).replace(" ", "")
        self.assertIn("Thesticks", shown)
        self.assertIn("Pretendpad39", shown)
        self.key(pygame.K_RETURN)  # a second press turns the page
        self.assertEqual((screen.page, relay.sent), (1, []))
        relay.problem = OSError("It was not sent.")
        self.choose("Send")
        self.settle()
        self.choose("OK")
        self.assertIs(self.app.stack[-1], screen)
        relay.problem = None
        self.choose("Send")
        self.settle()
        self.assertEqual([r["summary"] for r in relay.sent], ["Controller: The sticks"])
        self.choose("OK")
        self.assertEqual(len(self.app.stack), 1)

    def test_wrapping_loses_nothing(self):
        text = "word " * 60 + "x" * 900 + "  end"
        lines = self.app.wrap(text, 16, 600)
        self.assertEqual("".join(lines).replace(" ", ""), text.replace(" ", ""))
        self.assertTrue(all(self.app.font(16).size(line)[0] <= 600 for line in lines))

    def test_update_waits_for_unwritten_changes(self):
        self.app.profile.bindings[4] = p.Binding("key", usage=5)
        self.app.answer = ("9.0", "", False)
        self.app.step()
        self.assertEqual(len(self.app.stack), 1)
        self.app.update()
        self.assertFalse(self.demo.options.updated)

    def test_unplugged_while_writing_keeps_running(self):
        self.app.profile.bindings[4] = p.Binding("key", usage=5)
        self.demo.devices["keyboard"].silent = True
        self.app.write()
        self.app.draw()
        self.key(pygame.K_RETURN)
        self.app.draw()
        self.assertTrue(self.app.running)


if __name__ == "__main__":
    unittest.main()
