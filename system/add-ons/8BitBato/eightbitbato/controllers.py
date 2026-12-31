# SPDX-License-Identifier: GPL-3.0-or-later
"""8BitDo controller fixes for Batocera.

Writes correct EmulationStation profiles for 8BitDo pads that Batocera has no
profile for, or matches to the wrong one. Button numbers are worked out from
what the connected pad really reports, so they stay right across firmware
versions and drivers.

  8bitbato controllers                    show connected 8BitDo pads and what would change
  8bitbato controllers apply [--replace]  write the profiles (--replace also overrides your own mapping)
  8bitbato controllers auto on|off        apply by itself whenever a pad connects (on by default)
  8bitbato controllers remove             take out every profile this tool wrote
  8bitbato controllers pairing on|off     optional Bluetooth pairing workaround (UserspaceHID=false)
  8bitbato controllers report FILE        save details for troubleshooting
  8bitbato controllers watch              what the background service runs
"""
import contextlib
import hashlib
import io
import json
import os
import re
import select
import shutil
import struct
import subprocess
import sys
import time
import xml.etree.ElementTree as ET

try:
    from .xone import prefer_xone
except ImportError:  # loaded as a single file by tests/check_controllers.py
    prefer_xone = None

ROOT = os.environ.get("PADS8BITDO_ROOT", "")  # only used by the tests
DEVICES = ROOT + "/proc/bus/input/devices"
USB = ROOT + "/sys/bus/usb/devices"
USER_CFG = ROOT + "/userdata/system/configs/emulationstation/es_input.cfg"
SYSTEM_CFG = ROOT + "/usr/share/emulationstation/es_input.cfg"
HOME = ROOT + "/userdata/system/configs/8bitbato/controllers"
STATE = HOME + "/state.json"
PAIRING_FLAG = HOME + "/pairing-fix"
AUTO_OFF_FLAG = HOME + "/auto-off"
BT_CONF = ROOT + "/etc/bluetooth/input.conf"

VID = 0x2DC8
BTN_SOUTH, BTN_C, BTN_TL2 = 0x130, 0x132, 0x138
ABS_MISC, HAT_FIRST, HAT_LAST = 0x28, 0x10, 0x17

COMMON = {"pageup": 310, "pagedown": 311, "select": 314, "start": 315,
          "hotkey": 316, "l3": 317, "r3": 318}
# Batocera names buttons by SNES position: a = right, b = bottom, x = top, y = left
POSITIONAL = {"a": 305, "b": 304, "x": 308, "y": 307}
# Nintendo-labelled pads in D-input mode send the code of the printed letter
LABELLED = {"a": 304, "b": 305, "x": 307, "y": 308}
# stick and trigger axes: left x/y, right x/y, L2, R2
XBOX_AXES = (0, 1, 3, 4, 2, 5)
DINPUT_AXES = (0, 1, 2, 5, 10, 9)

DINPUT_PADS = {
    0x901B: POSITIONAL,                                        # Ultimate 3-mode
    0x3010: LABELLED, 0x6006: LABELLED, 0x6003: LABELLED,      # Pro 2
    0x6002: LABELLED, 0x6102: LABELLED,                        # SN30 Pro+
}
N64_MODKIT = 0x2869
MODELS = {0x901B: "Ultimate 3-mode (Bluetooth)", 0x200F: "Ultimate 3-mode (USB)",
          0x201B: "Ultimate 3-mode (2.4G)", 0x3010: "Pro 2", 0x6006: "Pro 2", 0x6003: "Pro 2",
          0x6002: "SN30 Pro+", 0x6102: "SN30 Pro+", 0x0651: "M30", 0x5006: "M30",
          N64_MODKIT: "N64 Mod Kit"}


class Pad:
    def __init__(self, name, bus, vid, pid, ver, keys, axes):
        self.name, self.bus, self.vid, self.pid, self.ver = name, bus, vid, pid, ver
        self.keys, self.axes = keys, axes

    @property
    def guid(self):
        # Batocera patches SDL to leave the name checksum (2nd field) at zero
        return struct.pack("<8H", self.bus, 0, self.vid, 0, self.pid, 0, self.ver, 0).hex()

    def button(self, code):
        """SDL button number: Batocera's SDL counts every key code from 0."""
        return sorted(self.keys).index(code) if code in self.keys else None

    def axis(self, code):
        """SDL axis number: hats are not counted."""
        usable = [a for a in sorted(self.axes) if a < ABS_MISC and not HAT_FIRST <= a <= HAT_LAST]
        return usable.index(code) if code in usable else None

    @property
    def model(self):
        return MODELS.get(self.pid, self.name) if self.vid == VID else self.name


def bits(text):
    """Decode a kernel capability bitmap ('ffff 0 0 1', highest word first)."""
    width = struct.calcsize("P") * 8
    value = 0
    for word in text.split():
        value = (value << width) | int(word, 16)
    return {i for i in range(value.bit_length()) if value >> i & 1}


def read_pads():
    with open(DEVICES, encoding="utf-8", errors="replace") as f:
        blocks = f.read().split("\n\n")
    pads = []
    for block in blocks:
        ident = re.search(r"^I: Bus=(\w+) Vendor=(\w+) Product=(\w+) Version=(\w+)", block, re.M)
        name = re.search(r'^N: Name="(.*)"$', block, re.M)
        if not ident or not name:
            continue
        caps = dict(re.findall(r"^B: (KEY|ABS)=(.*)$", block, re.M))
        pad = Pad(name[1], *(int(x, 16) for x in ident.groups()),
                  bits(caps.get("KEY", "")), bits(caps.get("ABS", "")))
        ours = pad.vid == VID or (pad.vid == 0x045E and "8bitdo" in pad.name.lower())
        # a gamepad has a bottom face button and a left stick; keyboards do not
        if ours and BTN_SOUTH in pad.keys and 0 in pad.axes:
            pads.append(pad)
    return pads


def load(path):
    if not os.path.exists(path):
        return ET.Element("inputList")
    return ET.parse(path).getroot()


def find(root, pad):
    for item in root.iter("inputConfig"):
        if item.get("deviceGUID") == pad.guid and item.get("deviceName") == pad.name:
            return item
    return None


def inputs_of(item):
    return sorted((i.get("name"), i.get("type"), i.get("id"), i.get("value")) for i in item)


def digest(item):
    return hashlib.sha256(json.dumps(inputs_of(item)).encode()).hexdigest()


def layout(pad, system):
    """Return {name: (type, code, value)} or None when the pad is not known for sure."""
    if pad.vid == VID and pad.pid == N64_MODKIT:
        for item in system.iter("inputConfig"):
            if item.get("deviceGUID", "")[8:20] == "c82d00006928":
                return {i.get("name"): (i.get("type"), int(i.get("code") or 16), int(i.get("value")))
                        for i in item}
        return None
    if BTN_C not in pad.keys and {2, 3, 4, 5} <= pad.axes:
        face, axes = POSITIONAL, XBOX_AXES
    elif pad.vid == VID and pad.pid in DINPUT_PADS and {2, 5} <= pad.axes:
        face, axes = DINPUT_PADS[pad.pid], DINPUT_AXES
    else:
        return None
    out = {n: ("button", c, 1) for n, c in {**face, **COMMON}.items()}
    lx, ly, rx, ry, l2, r2 = axes
    for n, c in (("joystick1left", lx), ("joystick1up", ly), ("joystick2left", rx), ("joystick2up", ry)):
        out[n] = ("axis", c, -1)
    for n, c, button in (("l2", l2, BTN_TL2), ("r2", r2, BTN_TL2 + 1)):
        out[n] = ("axis", c, 1) if c in pad.axes else ("button", button, 1)
    for n, v in (("up", 1), ("right", 2), ("down", 4), ("left", 8)):
        out[n] = ("hat", 16, v)
    return out


def build(pad, system):
    wanted = layout(pad, system)
    if wanted is None or not {16, 17} <= pad.axes:
        return None
    item = ET.Element("inputConfig", type="joystick", deviceName=pad.name, deviceGUID=pad.guid)
    for name, (kind, code, value) in sorted(wanted.items()):
        number = {"button": pad.button, "axis": pad.axis, "hat": lambda c: 0}[kind](code)
        if number is None:
            if name in ("a", "b", "x", "y", "start"):
                return None  # not the pad we think it is; leave it alone
            continue
        entry = ET.SubElement(item, "input", name=name, type=kind, id=str(number), value=str(value))
        if kind != "hat":
            entry.set("code", str(code))
    return item


def known_bad(pad, shipped):
    """SN30 Pro+ over USB: Batocera's first entry puts Home on a button that never fires."""
    return pad.vid == VID and pad.pid == 0x6002 and any(
        i.get("name") == "hotkey" and i.get("code") == "306" for i in shipped)


def plan(pad, user, system, state, replace=False):
    """Decide what to do for one pad: (action, reason, profile)."""
    profile = build(pad, system)
    mine = find(user, pad)
    key = pad.guid + "|" + pad.name
    if mine is not None:
        if profile is not None and inputs_of(mine) == inputs_of(profile):
            return "ok", "the correct profile is in place", None
        if profile is None:
            return "ok", "uses the mapping saved on this Batocera", None
        if digest(mine) != state.get(key) and not replace:
            return "skip", "you mapped this pad yourself; it was left alone", None
        return "write", "updates the saved profile", profile
    shipped = find(system, pad)
    if shipped is not None and not known_bad(pad, shipped):
        return "ok", "Batocera already has a profile for this exact pad", None
    if profile is None:
        return "unknown", "not a pad this tool knows; map it in Batocera's menu", None
    if shipped is not None:
        return "write", "fixes the Home/hotkey button", profile
    return "write", "Batocera has no exact profile for this pad", profile


def advice(pad):
    if pad.bus == 5 and (pad.vid, pad.pid) == (0x045E, 0x028E):
        return ". If RetroArch holds a stick by itself, start this pad in D-input mode"
    return ""


def read_state():
    try:
        with open(STATE) as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def save(user, state):
    os.makedirs(os.path.dirname(USER_CFG), exist_ok=True)
    os.makedirs(HOME, exist_ok=True)
    backup = HOME + "/es_input.cfg.before"
    if os.path.exists(USER_CFG) and not os.path.exists(backup):
        shutil.copy2(USER_CFG, backup)
    ET.indent(user, "\t")
    write(USER_CFG, b'<?xml version="1.0"?>\n' + ET.tostring(user, encoding="utf-8") + b"\n")
    write(STATE, json.dumps(state, indent=1).encode())


def write(path, data):
    with open(path + ".tmp", "wb") as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())
    os.replace(path + ".tmp", path)


def apply(replace=False, quiet=False):
    user, system, state = load(USER_CFG), load(SYSTEM_CFG), read_state()
    changed = []
    for pad in read_pads():
        action, reason, profile = plan(pad, user, system, state, replace)
        if not quiet:
            print(f"{pad.model}: {reason}")
        if action == "write":
            old = find(user, pad)
            if old is not None:
                user.remove(old)
            user.append(profile)
            state[pad.guid + "|" + pad.name] = digest(profile)
            changed.append(pad.model)
    if changed:
        save(user, state)
        print("Profile written for: " + ", ".join(changed) + ". Turn the pad off and on once to use it.",
              flush=True)
    return changed


def remove():
    user, state = load(USER_CFG), read_state()
    gone = 0
    for item in list(user):
        key = f"{item.get('deviceGUID')}|{item.get('deviceName')}"
        if key in state and digest(item) == state[key]:
            user.remove(item)
            gone += 1
    if gone:
        save(user, {})
    print(f"Removed {gone} profile(s).")


def usb_devices():
    found = []
    for name in sorted(os.listdir(USB)) if os.path.isdir(USB) else []:
        def read(attr):
            try:
                with open(f"{USB}/{name}/{attr}") as f:
                    return f.read().strip()
            except OSError:
                return ""
        if read("idVendor").lower() != "2dc8":
            continue
        drivers = set()
        for sub in os.listdir(f"{USB}/{name}"):
            link = f"{USB}/{name}/{sub}/driver"
            if sub.startswith(name + ":") and os.path.islink(link):
                drivers.add(os.path.basename(os.readlink(link)))
        found.append((read("idProduct"), read("product"), sorted(drivers)))
    return found


def status():
    user, system, state = load(USER_CFG), load(SYSTEM_CFG), read_state()
    pads = read_pads()
    if not pads:
        print("No 8BitDo controller is connected.")
    for pad in pads:
        action, reason, _ = plan(pad, user, system, state)
        mark = {"ok": "OK  ", "write": "FIX ", "skip": "SKIP", "unknown": "??  "}[action]
        print(f"{mark} {pad.model} [{pad.vid:04x}:{pad.pid:04x} v{pad.ver:04x} bus {pad.bus}]: {reason}{advice(pad)}")
    shared = {}
    for pad in pads:
        shared.setdefault(pad.guid, set()).add(pad.name)
    for names in shared.values():
        if len(names) > 1:
            print("WARN " + " and ".join(sorted(names)) + " share one ID in X-input mode, so some "
                  "emulators mix up their buttons. Start one of them in D-input mode instead.")
    for pid, product, drivers in usb_devices():
        print(f"USB  2dc8:{pid} {product}: driver {', '.join(drivers) or 'NONE'}")
    print("Bluetooth pairing workaround: " + ("on" if os.path.exists(PAIRING_FLAG) else "off"))


def flag(path, on):
    os.makedirs(HOME, exist_ok=True)
    if on:
        open(path, "w").close()
    elif os.path.exists(path):
        os.remove(path)


def is_on(path):
    return os.path.exists(path)


def pairing(on):
    flag(PAIRING_FLAG, on)
    set_pairing(on)


def rows():
    """(model, action, reason) for every connected pad."""
    user, system, state = load(USER_CFG), load(SYSTEM_CFG), read_state()
    found = []
    for pad in read_pads():
        action, reason, _ = plan(pad, user, system, state)
        found.append((pad.model, action, reason + advice(pad)))
    return found


def set_pairing(on):
    """Set or clear UserspaceHID=false. /etc resets at boot, so the service calls this again."""
    try:
        with open(BT_CONF) as f:
            lines = f.read().splitlines()
    except OSError:
        lines = []
    kept = [line for line in lines if not line.startswith("UserspaceHID=")]
    if on:
        if "[General]" not in kept:
            kept.insert(0, "[General]")
        kept.insert(kept.index("[General]") + 1, "UserspaceHID=false")
    if kept == lines:
        return
    write(BT_CONF, ("\n".join(kept) + "\n").encode())
    if not ROOT:
        subprocess.run(["/etc/init.d/S32bluetooth", "restart"], check=False)


def report_text():
    text = io.StringIO()
    with contextlib.redirect_stdout(text):
        status()
    with open(DEVICES, errors="replace") as f:
        for block in f.read().split("\n\n"):
            if "2dc8" in block.lower() or "8bitdo" in block.lower():
                # these two lines can hold Bluetooth addresses
                text.write("\n" + re.sub(r"^([UP]): .*$", r"\1: (hidden)", block, flags=re.M) + "\n")
    return text.getvalue()


def report(path):
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    write(path, report_text().encode())


def watch():
    if os.path.exists(PAIRING_FLAG):
        set_pairing(True)
    with open(DEVICES) as f:
        poller = select.poll()
        poller.register(f, select.POLLERR | select.POLLPRI)
        while True:
            try:
                if not os.path.exists(AUTO_OFF_FLAG):
                    for name in prefer_xone():
                        print(f"moved {name} from xpad to xone", flush=True)
                    apply(quiet=True)
                if read_pads():
                    report(HOME + "/report.txt")
            except (OSError, ET.ParseError) as err:
                print(f"skipped: {err}", flush=True)
            f.seek(0)
            f.read()
            poller.poll(30000)  # the kernel wakes this when an input device comes or goes
            time.sleep(1)


def main(args):
    command = args[0] if args else "status"
    if command == "status":
        status()
    elif command == "apply":
        apply(replace="--replace" in args)
    elif command == "watch":
        watch()
    elif command == "remove":
        remove()
    elif command == "pairing" and args[1:] in (["on"], ["off"]):
        pairing(args[1] == "on")
        print(f"Bluetooth pairing workaround is {args[1]}.")
    elif command == "auto" and args[1:] in (["on"], ["off"]):
        flag(AUTO_OFF_FLAG, args[1] == "off")
        print(f"Fixing controllers by itself is {args[1]}.")
    elif command == "report" and len(args) == 2:
        report(args[1])
        print(f"Saved {args[1]}")
    else:
        print(__doc__)
        return 2
    return 0

