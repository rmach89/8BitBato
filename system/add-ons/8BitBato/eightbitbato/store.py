# SPDX-License-Identifier: GPL-3.0-or-later
"""Profiles and automatic backups, as readable JSON files under /userdata."""
from __future__ import annotations

import json
import os
import re
import time
from pathlib import Path

from . import keys as k
from . import protocol as p

HOME = Path(os.environ.get("EIGHTBITBATO_DATA") or
            Path(os.environ.get("USERDATA", "/userdata")) / "system/configs/8bitbato")
PROFILES, BACKUPS, PADS = HOME / "profiles", HOME / "backups", HOME / "controller-backups"
KEEP_BACKUPS = 30
DEFAULT_NAME = "Batocera"

ACTIONS = {p.DOWN: "down", p.UP: "up", p.MOD_DOWN: "down", p.MOD_UP: "up", p.DELAY: "delay"}


def step_out(event: p.MacroEvent) -> str:
    if event.action == p.DELAY:
        return f"delay:{event.arg}"
    return f"{ACTIONS[event.action]}:{k.usage_long(event.arg)}"


def steps_in(text: str) -> list[p.MacroEvent]:
    """'delay:50', 'down:a', 'up:a', 'tap:ctrl+c' or just 'ctrl+c'."""
    verb, colon, rest = text.strip().partition(":")
    verb = verb.strip().casefold()
    if not colon or verb not in ("delay", "down", "up", "tap"):
        verb, rest = "tap", text.strip()
    if verb == "delay":
        if not rest.strip().isdigit() or int(rest) > 0xFFFF:
            raise ValueError("A delay is 0 to 65535 milliseconds, such as delay:50.")
        return [p.MacroEvent(p.DELAY, int(rest))]
    codes = combo(rest)
    down = [p.MacroEvent(p.MOD_DOWN if k.is_modifier(c) else p.DOWN, c) for c in codes]
    up = [p.MacroEvent(p.MOD_UP if k.is_modifier(c) else p.UP, c) for c in reversed(codes)]
    return down if verb == "down" else up if verb == "up" else down + up


def key_code(name: str) -> int:
    if re.fullmatch(r"0x[0-9a-fA-F]{1,2}", name.strip()):
        code = int(name, 16)
        if code in k.USAGE_LONG:
            return code
    return k.find(k.USAGES_BY_NAME, name)


def combo(text: str) -> list[int]:
    # A trailing + is the "Keypad +" key, not a separator
    parts = re.split(r"\+(?=.)", text.strip())
    return [key_code(part) for part in parts]


def target_in(text: str) -> p.Binding:
    """'f13', 'ctrl+c', 'left shift' or 'volume up'."""
    name = text.casefold().strip()
    if name.startswith("media:"):
        return p.Binding("media", usage=k.find(k.MEDIA_BY_NAME, name[6:]))
    if name.startswith("mouse:"):
        return p.Binding("mouse", usage=k.find(k.MOUSE_BY_NAME, name[6:]))
    try:
        codes = combo(text)
    except ValueError:
        if name.endswith("click"):
            return p.Binding("mouse", usage=k.find(k.MOUSE_BY_NAME, name))
        return p.Binding("media", usage=k.find(k.MEDIA_BY_NAME, name))
    if len(codes) == 1:
        code = codes[0]
        return p.Binding("key", mod=code) if k.is_modifier(code) else p.Binding("key", usage=code)
    if len(codes) != 2 or not k.is_modifier(codes[0]) or k.is_modifier(codes[1]):
        raise ValueError("A key can send one key, or one of Ctrl/Shift/Alt/Super plus one key. "
                         "Use a macro for more.")
    return p.Binding("key", mod=codes[0], usage=codes[1])


def target_out(binding: p.Binding) -> str:
    if binding.kind == "media":
        return "media:" + k.MEDIA_LONG.get(binding.usage, f"{binding.usage:#x}")
    if binding.kind == "mouse":
        return "mouse:" + k.MOUSE_LONG[binding.usage]
    return "+".join(k.usage_long(c) for c in (binding.mod, binding.usage) if c)


def to_json(profile: p.Profile) -> dict:
    entries = {}
    for source, b in sorted(profile.bindings.items()):
        entry: dict = {"key": k.source_title(source)}
        if b.kind in ("key", "media", "mouse"):
            entry["sends"] = target_out(b)
        elif b.kind == "macro":
            entry["macro"] = {"name": b.macro_name, "repeats": b.repeats, "steps": [step_out(e) for e in b.events]}
        elif b.kind == "off":
            entry["off"] = True
        else:  # a kind this tool cannot write; noted so the backup is honest about it
            entry["unsupported"] = [b.type_code, b.mod, b.usage]
        entries[f"{source:#04x}"] = entry
    return {"format": 1, "device": "8BitDo Retro Mechanical Keyboard", "name": profile.name, "keys": entries}


def from_json(data) -> p.Profile:
    if not isinstance(data, dict) or data.get("format") != 1 or not isinstance(data.get("keys"), dict):
        raise ValueError("This is not a keyboard profile file.")
    if not isinstance(data.get("name"), str):
        raise ValueError("The profile has no name.")
    p.encode_text(data["name"])
    profile = p.Profile(data["name"])
    try:
        for code, entry in data["keys"].items():
            source = int(code, 16)
            if "unsupported" in entry:
                continue
            if "macro" in entry:
                m = entry["macro"]
                events = tuple(e for step in m["steps"] for e in steps_in(step))
                binding = p.Binding("macro", macro_name=str(m["name"]), repeats=int(m["repeats"]), events=events)
            elif entry.get("off"):
                binding = p.Binding("off")
            else:
                sends = entry["sends"]
                media = re.fullmatch(r"media:0x([0-9a-f]+)", sends)
                binding = p.Binding("media", usage=int(media[1], 16)) if media else target_in(sends)
            p.check_binding(source, binding)
            profile.bindings[source] = binding
    except (KeyError, TypeError, AttributeError) as exc:
        raise ValueError("The profile file is damaged.") from exc
    return profile


def write(path: Path, profile: p.Profile) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.new")
    temporary.write_text(json.dumps(to_json(profile), indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    temporary.replace(path)
    return path


def read(path: Path) -> p.Profile:
    try:
        return from_json(json.loads(Path(path).read_text(encoding="utf-8")))
    except (OSError, UnicodeDecodeError) as exc:
        raise ValueError(f"Could not read {path}.") from exc
    except json.JSONDecodeError as exc:
        raise ValueError("The profile file is damaged.") from exc


def profile_path(name: str) -> Path:
    safe = re.sub(r"[^\w -]", "_", name).strip() or "profile"
    return PROFILES / f"{safe}.json"


def profiles() -> list[Path]:
    return sorted(PROFILES.glob("*.json"), key=lambda f: f.stem.casefold())


def backups() -> list[Path]:
    return sorted(BACKUPS.glob("*.json"), reverse=True)


def backup(profile: p.Profile) -> Path | None:
    """Saves what is on the keyboard before it is changed. An empty keyboard needs none."""
    if not profile.name and not profile.bindings:
        return None
    stamp = time.strftime("%Y-%m-%d_%H-%M-%S")
    path, n = BACKUPS / f"{stamp}.json", 1
    while path.exists():
        n += 1
        path = BACKUPS / f"{stamp}_{n}.json"
    write(path, profile)
    for old in backups()[KEEP_BACKUPS:]:
        old.unlink(missing_ok=True)
    return path


def pad_backups(product: str) -> list[Path]:
    return sorted(PADS.glob(f"{product}_*.bin"), reverse=True)


def backup_pad(product: str, raw: bytes) -> None:
    """The controller's whole record. The very first one is always kept; it is how the controller came."""
    old = pad_backups(product)
    if old and old[0].read_bytes() == raw:
        return
    PADS.mkdir(parents=True, exist_ok=True)
    path = PADS / f"{product}_{time.strftime('%Y-%m-%d_%H-%M-%S')}.bin"
    n = 1
    while path.exists():
        n += 1
        path = PADS / f"{product}_{time.strftime('%Y-%m-%d_%H-%M-%S')}_{n}.bin"
    temporary = path.with_suffix(".new")
    temporary.write_bytes(raw)
    temporary.replace(path)
    for extra in old[KEEP_BACKUPS:-1]:
        extra.unlink(missing_ok=True)
