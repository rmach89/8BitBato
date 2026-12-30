# SPDX-License-Identifier: GPL-3.0-or-later
"""8BitBato: unofficial settings and fixes for 8BitDo keyboards, mice and controllers.

  8bitbato                              open the window
  8bitbato --demo                       open the window with pretend devices
  8bitbato status                       what is connected
  8bitbato show                         what is stored on the keyboard
  8bitbato map KEY TARGET               map caps_lock "left ctrl" / map "super a" f13 / map f12 "volume up"
  8bitbato macro KEY NAME STEP...       macro f5 copy ctrl+c delay:50 ctrl+v   (--repeat N)
  8bitbato reset KEY                    make a key normal again
  8bitbato name NAME                    rename the profile on the keyboard
  8bitbato erase --yes                  remove the whole profile (a backup is kept)
  8bitbato save FILE | load FILE        profile to and from a file
  8bitbato keys                         names for KEY and TARGET
  8bitbato mouse                        mouse settings
  8bitbato mouse rate 1000              polling rate
  8bitbato mouse dpi 1600               one of the mouse's own DPI steps
  8bitbato mouse button front f15       right-side button: front or rear, F13 to F24
  8bitbato controllers                  connected controllers (controllers --help for more)
  8bitbato ports on|off                 show or hide it in Ports (F1 always keeps it)
  8bitbato update [--check]             update from the repository, or only look
"""
from __future__ import annotations

import argparse
import re
import sys
from dataclasses import replace
from pathlib import Path

from . import __version__
from . import keys as k
from . import protocol as p
from . import store
from .service import Service


def source(name: str) -> int:
    if re.fullmatch(r"0x[0-9a-fA-F]{2}", name) and int(name, 16) in k.SOURCE_TITLES:
        return int(name, 16)
    return k.find(k.SOURCES_BY_NAME, name)


def show(profile: p.Profile) -> None:
    print(f"Profile: {profile.name or '(none)'}")
    for code, b in sorted(profile.bindings.items()):
        print(f"  {k.source_title(code):16} {b.summary()}")
    if not profile.bindings:
        print("  Every key is normal.")


def change(service: Service, edit) -> None:
    old = service.load("keyboard")
    new = old.clone()
    edit(new)
    new.name = new.name or store.DEFAULT_NAME
    show(service.save_keyboard(new, old))
    print("Stored on the keyboard. It applies while the heart light is on.")


def mouse(service: Service, args: list[str]) -> None:
    s = service.load("mouse")
    if args:
        if args[0] == "rate" and len(args) == 2:
            s = replace(s, rate=int(args[1]))
        elif args[0] == "dpi" and len(args) == 2:
            if int(args[1]) not in s.dpis:
                raise ValueError("This mouse has these DPI steps: " + ", ".join(map(str, s.dpis)))
            s = replace(s, stage=s.dpis.index(int(args[1])))
        elif args[0] == "button" and len(args) == 3 and args[1] in ("front", "rear") \
                and re.fullmatch(r"[fF](1[3-9]|2[0-4])", args[2]):
            sides = list(s.buttons)
            sides[args[1] == "rear"] = int(args[2][1:])
            s = replace(s, buttons=tuple(sides))
        else:
            raise ValueError("Use: mouse rate N, mouse dpi N, or mouse button front|rear F13-F24.")
        s = service.save_mouse(s)
    names = [f"F{b}" if b > 0 else "off" if b == 0 else "other" for b in s.buttons]
    print(f"Firmware {s.version}\nPolling rate {s.rate} Hz (of {', '.join(map(str, s.rates))})")
    print(f"DPI {s.dpis[s.stage]} (of {', '.join(map(str, s.dpis))})\nRight-side buttons: front {names[0]}, rear {names[1]}")


def run(argv: list[str], service: Service) -> None:
    parser = argparse.ArgumentParser(prog="8bitbato", add_help=False)
    parser.add_argument("command")
    parser.add_argument("args", nargs="*")
    parser.add_argument("--yes", action="store_true")
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--repeat", type=int, default=1)
    o = parser.parse_intermixed_args(argv)
    need = {"map": 2, "reset": 1, "name": 1, "save": 1, "load": 1}.get(o.command)
    if need is not None and len(o.args) != need or o.command == "macro" and len(o.args) < 3:
        raise ValueError(f"See 8bitbato --help for how to use {o.command}.")
    if o.command == "status":
        found = service.discover()
        for f in found:
            print(f"{f.kind}: {f.link}, 2dc8:{f.product}, {f.path}")
        if not found:
            print("No supported 8BitDo keyboard or mouse found.")
    elif o.command == "show":
        show(service.load("keyboard"))
    elif o.command == "keys":
        print("Keys you can change:\n  " + ", ".join(k.SOURCE_TITLES.values()))
        print("Keys they can send:\n  " + ", ".join(k.USAGE_LONG.values()))
        print("Media keys they can send:\n  " + ", ".join(k.MEDIA_LONG.values()))
    elif o.command == "map":
        code, target = source(o.args[0]), store.target_in(o.args[1])
        change(service, lambda new: new.bindings.__setitem__(code, target))
    elif o.command == "macro":
        code = source(o.args[0])
        events = tuple(e for step in o.args[2:] for e in store.steps_in(step))
        binding = p.Binding("macro", macro_name=o.args[1], repeats=o.repeat, events=events)
        change(service, lambda new: new.bindings.__setitem__(code, binding))
    elif o.command == "reset":
        code = source(o.args[0])
        change(service, lambda new: new.bindings.pop(code, None))
    elif o.command == "name":
        if not o.args[0].strip():
            raise ValueError("A profile needs a name. To remove it, use: 8bitbato erase --yes")
        change(service, lambda new: setattr(new, "name", o.args[0]))
    elif o.command == "erase":
        if not o.yes:
            raise ValueError("This removes the whole profile from the keyboard. Add --yes to do it.")
        show(service.erase_keyboard())
    elif o.command == "save":
        print("Saved", store.write(Path(o.args[0]), service.load("keyboard")))
    elif o.command == "load":
        loaded = store.read(Path(o.args[0]))

        def edit(new):
            new.name, new.bindings = loaded.name, loaded.bindings
        change(service, edit)
    elif o.command == "mouse":
        mouse(service, o.args)
    elif o.command == "ports":
        if o.args and o.args not in (["on"], ["off"]):
            raise ValueError("Use: 8bitbato ports on, or 8bitbato ports off.")
        if o.args:
            service.options.set_ports(o.args[0] == "on")
        print("Ports entry: " + ("on" if service.options.ports_on() else "off"))
    elif o.command == "update":
        latest, store_name = service.options.check(), service.options.managed_by()
        if not latest:
            print(f"8BitBato {__version__} is the newest version.")
        elif o.check or store_name:
            print(f"Version {latest} is out (this is {__version__}). "
                  + (f"Update it in {store_name}." if store_name else "Run: 8bitbato update"))
        else:
            service.options.update()
            print(f"Updated to {latest}.")
    else:
        raise ValueError(f"Unknown command {o.command}. See 8bitbato --help.")


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if argv and argv[0] in ("-h", "--help", "help"):
        print(__doc__)
        return 0
    if argv and argv[0] == "controllers":
        from xml.etree.ElementTree import ParseError

        from . import controllers
        try:
            return controllers.main(argv[1:])
        except (OSError, ParseError) as exc:
            print(f"8bitbato: {exc}", file=sys.stderr)
            return 1
    demo = None
    if "--demo" in argv:
        from .sim import Demo
        demo = Demo()
        argv = [a for a in argv if a != "--demo"]
    service = Service(demo)
    if not argv:
        from .ui import main as window
        return window(service)
    try:
        run(argv, service)
    except (OSError, ValueError) as exc:
        print(f"8bitbato: {exc}", file=sys.stderr)
        return 1
    return 0
