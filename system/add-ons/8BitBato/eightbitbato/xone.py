# SPDX-License-Identifier: GPL-3.0-or-later
"""Hand 8BitDo Xbox-protocol pads (such as the Ultimate 3-mode on USB or 2.4G) to xone.

On Batocera 44 the xpad driver can take these pads first, which loses the LED and the
profiles stored on the pad. Batocera 45 fixes this itself, so there this does nothing.
Call prefer_xone() at service start and whenever an input device connects.
"""
import os
import subprocess

ROOT = os.environ.get("PADS8BITDO_ROOT", "")  # only used by the tests
USB = ROOT + "/sys/bus/usb"
_gave_up = set()


def _read(path):
    try:
        with open(path) as f:
            return f.read().strip().lower()
    except OSError:
        return ""


def _write(path, text):
    with open(path, "w") as f:
        f.write(text)


def _driver(interface):
    link = f"{USB}/devices/{interface}/driver"
    return os.path.basename(os.readlink(link)) if os.path.islink(link) else ""


def candidates():
    """USB interfaces of 8BitDo pads that speak the Xbox One protocol but are held by xpad."""
    found = []
    for name in sorted(os.listdir(USB + "/devices")) if os.path.isdir(USB + "/devices") else []:
        if ":" not in name:
            continue
        path = f"{USB}/devices/{name}"
        kind = tuple(_read(f"{path}/{a}") for a in
                     ("bInterfaceClass", "bInterfaceSubClass", "bInterfaceProtocol", "bInterfaceNumber"))
        # Xbox 360 style pads (subclass 5d) must stay with xpad: xone can't drive them
        if kind == ("ff", "47", "d0", "00") and _read(f"{USB}/devices/{name.split(':')[0]}/idVendor") == "2dc8" \
                and _driver(name).startswith("xpad"):
            found.append(name)
    return found


def prefer_xone(write=_write, driver=_driver):
    """Move each candidate to xone. Puts the old driver back if xone refuses. Returns those moved."""
    moved = []
    todo = [name for name in candidates() if name not in _gave_up]
    if todo and not os.path.isdir(USB + "/drivers/xone-wired") and not ROOT:
        subprocess.run(["modprobe", "xone_wired"], check=False, stderr=subprocess.DEVNULL)
    if not os.path.isdir(USB + "/drivers/xone-wired"):
        return moved
    for name in todo:
        old = driver(name)
        try:
            write(f"{USB}/drivers/{old}/unbind", name)
        except OSError:
            continue  # unplugged meanwhile
        try:
            write(f"{USB}/drivers/xone-wired/bind", name)
            moved.append(name)
        except OSError:
            _gave_up.add(name)
            try:
                write(f"{USB}/drivers/{old}/bind", name)
            except OSError:
                pass
    return moved
