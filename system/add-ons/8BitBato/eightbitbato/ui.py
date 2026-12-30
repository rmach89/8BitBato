# SPDX-License-Identifier: GPL-3.0-or-later
"""The full-screen window. Works with a controller, a keyboard or a mouse.

Everything is laid out on a 1280x720 grid and drawn at the screen's own size.
A Screen builds a list of Buttons; the App moves the focus between them.
"""
from __future__ import annotations

import os
import threading
import time
from dataclasses import dataclass, replace
from typing import Callable
from xml.etree.ElementTree import ParseError

os.environ.setdefault("PYGAME_HIDE_SUPPORT_PROMPT", "1")
import pygame  # noqa: E402

from . import __version__, hidraw, store  # noqa: E402
from . import keys as k  # noqa: E402
from . import protocol as p  # noqa: E402
from .layout import ROWS  # noqa: E402

W, H = 1280, 720
CASE, PANEL, DARK, KEY = (196, 176, 150), (222, 206, 182), (52, 40, 34), (78, 60, 51)
GREY, RED, INK, PAPER = (150, 132, 112), (190, 48, 46), (43, 33, 28), (250, 243, 230)
FOCUS, CHANGED, GREEN = (255, 214, 64), (66, 118, 170), (52, 122, 72)
STRIPES = ((200, 62, 52), (222, 134, 50), (232, 200, 72), (82, 150, 84), (66, 110, 170))
ARROWS = {"↑": "Up", "↓": "Dn", "←": "Lt", "→": "Rt"}
MODS = ((0, "None"), (0xE0, "Ctrl"), (0xE1, "Shift"), (0xE2, "Alt"), (0xE3, "Super"))
# SDL numbers its media keys apart from the keyboard ones
SDL_MEDIA = {127: 0xE2, 128: 0xE9, 129: 0xEA, 258: 0xB5, 259: 0xB6, 261: 0xCD}


@dataclass
class Button:
    x: float
    y: float
    w: float
    h: float
    text: str
    action: Callable | None
    color: tuple = PANEL
    ink: tuple = INK
    note: str = ""
    size: int = 22
    tag: object = None


class Screen:
    title = ""

    def __init__(self, app):
        self.app, self.focus = app, 0
        self.items: list[Button] = []

    def build(self) -> list[Button]:
        return []

    def paint(self) -> None:
        pass

    def event(self, event) -> bool:
        return False

    def tick(self) -> None:
        pass

    def back(self) -> None:
        self.app.pop()

    def refresh(self) -> None:
        self.items = self.build()
        self.focus = max(0, min(self.focus, len(self.items) - 1))


def grid(entries, x, y, w, h, columns, gap=8, size=20):
    """Buttons in rows. entries: (text, action, color, ink)."""
    out = []
    for i, (text, action, color, ink) in enumerate(entries):
        out.append(Button(x + i % columns * (w + gap), y + i // columns * (h + gap), w, h, text, action,
                          color, ink, size=size))
    return out


class KeyboardScreen(Screen):
    title = "Keyboard"

    def build(self):
        a = self.app
        items = tabs(a, "keyboard")
        if a.profile is None:
            return items + [Button(490, 420, 300, 56, "Try again", a.reload, GREEN, PAPER)]
        for r, row in enumerate(ROWS):
            x = 48.0
            for cell in row:
                if cell.kind == "key":
                    color, ink = KEY, PAPER
                    if cell.role.startswith("super"):
                        color = RED
                    label = ARROWS.get(cell.label, cell.label)
                    items.append(self.key(cell.code, x, 128 + r * 58, cell.span * 16 - 4, label, color, ink))
                x += cell.span * 16
        for i, (jack, code_a, code_b, _unused) in enumerate(k.JACKS):
            x = 48 + i * 298
            for j, (code, letter) in enumerate(((code_b, "B"), (code_a, "A"))):
                items.append(self.key(code, x + 90 + j * 100, 498, 92, letter, RED, PAPER))
        n = len(a.changes())
        items += [
            Button(48, 640, 300, 56, f"Write to keyboard ({n})" if n else "Nothing to write",
                   a.write if n else None, GREEN if n else GREY, PAPER),
            Button(358, 640, 200, 56, "Undo changes", a.revert if n else None, PANEL if n else GREY),
            Button(568, 640, 300, 56, f"Name: {a.profile.name or 'none'}", lambda: a.push(NameScreen(a))),
            Button(878, 640, 200, 56, "Profiles", lambda: a.push(ProfilesScreen(a))),
            Button(1088, 640, 144, 56, "Quit", a.quit),
        ]
        return items

    def key(self, code, x, y, w, label, color, ink):
        a = self.app
        binding = a.profile.bindings.get(code)
        note = binding.summary() if binding else ""
        if binding != a.stored.bindings.get(code):
            color, note = CHANGED, note or "normal"
        elif binding:
            color = GREEN
        return Button(x, y, w, 54, label, lambda: a.push(KeyScreen(a, code)), color, ink, note, 20, code)

    def paint(self):
        a = self.app
        if a.profile is None:
            a.text(a.problem or "Looking for the keyboard...", W / 2, 300, 24, INK, "center", 1000)
            return
        for i, (jack, *_rest) in enumerate(k.JACKS):
            a.text(f"Jack {jack}", 48 + i * 298, 514, 22, INK)
        item = self.items[self.focus] if self.items else None
        if item and item.tag:
            binding = a.profile.bindings.get(item.tag)
            default = "does nothing until you map it" if item.tag in k.FEATURED else "normal"
            a.text(f"{k.source_title(item.tag)}: {describe(binding) if binding else default}", 48, 574, 24, INK, width=1180)
        else:
            a.text("Choose a key to change what it sends. Blue keys are not written yet.", 48, 574, 22, INK)
        a.text("Mappings apply while the heart light on the keyboard is on.", 48, 606, 18, KEY)

    def back(self):
        self.app.quit()


def describe(b: p.Binding) -> str:
    if b.kind == "macro":
        return f"macro {b.macro_name or 'without a name'}, {len(b.events)} steps, plays {b.repeats}x"
    if b.kind == "opaque":
        return "set to something this app can't show (left as it is)"
    if b.kind == "off":
        return "off"
    return "sends " + store.target_out(b).removeprefix("media:").replace("+", " + ", 1)


def tabs(app, current):
    out = []
    for i, name in enumerate(("keyboard", "mouse", "controllers", "settings")):
        out.append(Button(640 + i * 150, 30, 142, 46, name.title(), lambda n=name: app.tab(n),
                          DARK if name == current else PANEL, PAPER if name == current else INK))
    return out


class KeyScreen(Screen):
    def __init__(self, app, code):
        super().__init__(app)
        self.code, self.title = code, k.source_title(code)
        self.focus = 1

    def set(self, binding):
        if binding is None or p.is_default(self.code, binding):
            self.app.profile.bindings.pop(self.code, None)
        else:
            self.app.profile.bindings[self.code] = binding
        self.app.home()

    def build(self):
        a = self.app
        current = a.profile.bindings.get(self.code)
        entries = [
            ("Back", a.pop, PANEL, INK),
            ("Press the key it should send", lambda: a.push(CaptureScreen(a, self)), GREEN, PAPER),
            ("Pick from a list", lambda: a.push(PickScreen(a, self)), PANEL, INK),
            ("Macro (several keys)", lambda: a.push(MacroScreen(a, self, current)), PANEL, INK),
            ("Make it normal again", (lambda: self.set(None)) if current else None, PANEL if current else GREY, INK),
        ]
        return grid(entries, 340, 230, 600, 64, 1, 12, 24)

    def paint(self):
        b = self.app.profile.bindings.get(self.code)
        self.app.text("Now: " + (describe(b) if b else "normal"), W / 2, 150, 26, INK, "center", 1000)


class CaptureScreen(Screen):
    """Waits for a key, or for one modifier and a key."""
    title = "Press a key"

    def __init__(self, app, target):
        super().__init__(app)
        self.target, self.held, self.until = target, 0, time.monotonic() + 8

    def build(self):
        return [Button(490, 420, 300, 56, "Cancel", self.app.pop)]

    def paint(self):
        left = max(0, int(self.until - time.monotonic()) + 1)
        self.app.text(f"Press the key that {self.target.title} should send.", W / 2, 230, 30, INK, "center")
        self.app.text("You can hold Ctrl, Shift, Alt or Super with it.", W / 2, 285, 22, INK, "center")
        self.app.text(f"Goes back by itself in {left} s.", W / 2, 330, 20, KEY, "center")

    def tick(self):
        if time.monotonic() > self.until:
            self.app.pop()

    def event(self, event):
        if event.type == pygame.KEYDOWN:
            code = event.scancode
            if k.is_modifier(code):
                self.held = code
            elif code in SDL_MEDIA:
                self.target.set(p.Binding("media", usage=SDL_MEDIA[code]))
            elif code in k.USAGE_LONG:
                self.target.set(p.Binding("key", mod=self.held, usage=code))
            return True
        if event.type == pygame.KEYUP:
            if self.held and event.scancode == self.held:
                self.target.set(p.Binding("key", mod=self.held))
            return True
        return False


class PickScreen(Screen):
    title = "Pick a key"
    groups = ("Media", "Letters", "Digits", "Function", "Navigation", "Typing", "Symbols", "Keypad", "Modifiers")

    def __init__(self, app, target):
        super().__init__(app)
        self.target, self.group, self.mod = target, "Media", 0

    def choose(self, **what):
        for name, value in what.items():
            setattr(self, name, value)
        self.refresh()

    def build(self):
        a = self.app
        items = [Button(48, 30, 120, 46, "Back", a.pop)]
        items += grid([(g, lambda g=g: self.choose(group=g), DARK if g == self.group else PANEL,
                        PAPER if g == self.group else INK) for g in self.groups], 48, 110, 124, 46, 9, 8, 18)
        if self.group == "Media":
            keys = [(long, lambda c=c: self.target.set(p.Binding("media", usage=c))) for c, long, _s in k.MEDIA]
        elif self.group == "Modifiers":
            keys = [(long, lambda c=c: self.target.set(p.Binding("key", mod=c))) for c, long, _s in k.MODIFIERS]
        else:
            keys = [(long, lambda c=c: self.target.set(p.Binding("key", mod=self.mod, usage=c)))
                    for c, long, _s, g in k.USAGES if g == self.group]
            items += [Button(230 + i * 130, 176, 122, 44, name, lambda m=m: self.choose(mod=m),
                             DARK if m == self.mod else PANEL, PAPER if m == self.mod else INK, size=20)
                      for i, (m, name) in enumerate(MODS)]
        return items + grid([(t, f, KEY, PAPER) for t, f in keys], 48, 250, 190, 52, 6, 9, 20)

    def paint(self):
        if self.group not in ("Media", "Modifiers"):
            self.app.text("Hold with it:", 48, 186, 22, INK)


class MacroScreen(Screen):
    title = "Macro"

    def __init__(self, app, target, current):
        super().__init__(app)
        self.target, self.title = target, f"Macro on {target.title}"
        macro = current if current and current.kind == "macro" else None
        self.name = macro.macro_name if macro else f"Macro {target.title}".replace("·", " ")[:14]
        self.events = list(macro.events) if macro else []
        self.repeats = macro.repeats if macro else 1
        self.recording, self.down, self.last, self.message = False, [], 0.0, ""
        self.focus = 1

    def record(self):
        self.events, self.down, self.recording, self.last = [], [], True, time.monotonic()
        self.refresh()

    def stop(self):
        while self.down:  # never leave a key stuck down
            code = self.down.pop()
            self.events.append(p.MacroEvent(p.MOD_UP if k.is_modifier(code) else p.UP, code))
        self.recording = False
        self.refresh()

    def even(self):
        self.events = [p.MacroEvent(p.DELAY, 20) if e.action == p.DELAY else e for e in self.events]
        self.refresh()

    def times(self, change):
        self.repeats = max(1, min(99, self.repeats + change))
        self.refresh()

    def use(self):
        self.target.set(p.Binding("macro", macro_name=self.name, repeats=self.repeats, events=tuple(self.events)))

    def build(self):
        if self.recording:
            return [Button(440, 600, 400, 60, "Stop recording", self.stop, RED, PAPER)]
        ready = bool(self.events)
        return [
            Button(48, 30, 120, 46, "Back", self.app.pop),
            Button(48, 600, 250, 60, "Record again" if ready else "Record", self.record, RED, PAPER),
            Button(308, 600, 250, 60, "Short even pauses", self.even if ready else None, PANEL if ready else GREY),
            Button(590, 600, 60, 60, "-", lambda: self.times(-1)),
            Button(790, 600, 60, 60, "+", lambda: self.times(1)),
            Button(882, 600, 350, 60, "Use this macro", self.use if ready else None, GREEN if ready else GREY, PAPER),
        ]

    def paint(self):
        a = self.app
        if self.recording:
            a.text("Recording: type the keys now. It stops 3 seconds after the last key.", 48, 110, 24, RED)
        elif not self.events:
            a.text("Press Record, then type the keys the macro should play. The pauses are kept too.", 48, 110, 24, INK)
        else:
            a.text(f"{len(self.events)} of {p.MAX_STEPS} steps", 48, 110, 24, INK)
        for i, e in enumerate(self.events[-60:]):
            a.text(e.label(), 48 + i // 15 * 296, 156 + i % 15 * 28, 20, INK)
        if not self.recording:
            a.text(f"Play {self.repeats}x", 720, 618, 24, INK, "center")

    def tick(self):
        if self.recording and time.monotonic() - self.last > (3 if self.events else 8):
            self.stop()

    def event(self, event):
        if not self.recording or event.type not in (pygame.KEYDOWN, pygame.KEYUP):
            return False
        code, now, pressed = event.scancode, time.monotonic(), event.type == pygame.KEYDOWN
        if code not in k.USAGE_LONG or pressed == (code in self.down):
            return True
        if self.events:
            self.events.append(p.MacroEvent(p.DELAY, max(1, min(0xFFFF, round((now - self.last) * 1000)))))
        self.last = now
        if k.is_modifier(code):
            action = p.MOD_DOWN if pressed else p.MOD_UP
        else:
            action = p.DOWN if pressed else p.UP
        self.events.append(p.MacroEvent(action, code))
        (self.down.append if pressed else self.down.remove)(code)
        # Room for a pause and a key, and for letting go of everything held
        if len(self.events) + 2 + len(self.down) + 1 > p.MAX_STEPS:
            self.stop()
        return True

    def back(self):
        self.stop() if self.recording else self.app.pop()


class NameScreen(Screen):
    title = "Profile name"

    def __init__(self, app):
        super().__init__(app)
        self.name = app.profile.name or store.DEFAULT_NAME

    def build(self):
        ok = bool(self.name.strip())
        letters = [(c, lambda c=c: self.type(c), KEY, PAPER) for c in "ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-"]
        letters.append(("Space", lambda: self.type(" "), KEY, PAPER))
        return grid(letters, 134, 270, 74, 48, 13, 4) + [
            Button(134, 470, 240, 56, "Delete letter", lambda: self.type("")),
            Button(520, 470, 240, 56, "Cancel", self.app.pop),
            Button(900, 470, 246, 56, "Use this name", self.use if ok else None, GREEN if ok else GREY, PAPER)]

    def type(self, text):
        new = self.name + text if text else self.name[:-1]
        if len(new.encode("utf-16-be")) <= p.NAME_BYTES:
            self.name = new
        self.refresh()

    def use(self):
        self.app.profile.name = self.name.strip()
        self.app.home()

    def paint(self):
        self.app.text(self.name + "_", W / 2, 150, 40, INK, "center")
        self.app.text("Up to 14 letters. You can also type it.", W / 2, 215, 20, KEY, "center")

    def event(self, event):
        if event.type != pygame.KEYDOWN:
            return False
        if event.key == pygame.K_BACKSPACE:
            self.type("")
        elif event.key in (pygame.K_RETURN, pygame.K_KP_ENTER) and self.name.strip() and self.focus == 0:
            self.use()
        elif event.unicode and event.unicode.isprintable() and (event.unicode != " " or self.focus == 0):
            self.type(event.unicode)
        else:
            return False
        return True


class ProfilesScreen(Screen):
    title = "Profiles"
    per_page = 7

    def __init__(self, app, backups=False):
        super().__init__(app)
        self.backups, self.page = backups, 0
        self.title = "Automatic backups" if backups else "Saved profiles"

    def files(self):
        return store.backups() if self.backups else store.profiles()

    def turn(self, by):
        self.page += by
        self.refresh()

    def load(self, path):
        try:
            profile = store.read(path)
        except ValueError as exc:
            return self.app.say(str(exc))
        self.app.profile = profile
        self.app.home()
        self.app.note = "Loaded. Check the blue keys, then choose Write to keyboard."

    def save(self):
        a = self.app
        profile = a.profile.clone()
        profile.name = profile.name or store.DEFAULT_NAME
        path = store.profile_path(profile.name)

        def go():
            try:
                store.write(path, profile)
            except OSError as exc:
                return a.say(f"Could not save the profile: {exc}")
            self.refresh()
            a.note = f"Saved {path.name}."
        if path.exists():
            a.ask(f"Replace the saved profile {path.stem}?", "Replace", go)
        else:
            go()

    def erase(self):
        self.app.ask("Remove the profile from the keyboard? Every key becomes normal again. A backup is saved first.",
                     "Remove it", self.app.erase)

    def build(self):
        a, files = self.app, self.files()
        self.page = max(0, min(self.page, (len(files) - 1) // self.per_page))
        shown = files[self.page * self.per_page:(self.page + 1) * self.per_page]
        items = [Button(48, 30, 120, 46, "Back", a.pop)]
        items += [Button(48, 120 + i * 66, 700, 58, f.stem.replace("_", "  ") if self.backups else f.stem,
                         lambda f=f: self.load(f), PANEL) for i, f in enumerate(shown)]
        if self.page:
            items.append(Button(48, 600, 200, 52, "Newer" if self.backups else "Previous", lambda: self.turn(-1)))
        if (self.page + 1) * self.per_page < len(files):
            items.append(Button(548, 600, 200, 52, "Older" if self.backups else "Next", lambda: self.turn(1)))
        if not self.backups:
            items += [Button(800, 120, 432, 58, "Save these settings", self.save, GREEN, PAPER),
                      Button(800, 186, 432, 58, "Automatic backups", lambda: a.push(ProfilesScreen(a, True))),
                      Button(800, 252, 432, 58, "Remove profile from keyboard", self.erase, RED, PAPER)]
        return items

    def paint(self):
        if not self.files():
            self.app.text("None yet.", 48, 130, 24, INK)
        self.app.text("Files are in " + str(store.BACKUPS if self.backups else store.PROFILES), 48, 676, 18, KEY)


class MouseScreen(Screen):
    title = "Mouse"

    def set(self, **what):
        self.app.mouse = replace(self.app.mouse, **what)
        self.refresh()

    def side(self, which, by):
        buttons = list(self.app.mouse.buttons)
        now = buttons[which]
        buttons[which] = 13 if now < 13 else 13 + (now - 13 + by) % 12
        self.set(buttons=tuple(buttons))

    def build(self):
        a = self.app
        items = tabs(a, "mouse")
        s = a.mouse
        if s is None:
            return items + [Button(490, 420, 300, 56, "Try again", a.reload, GREEN, PAPER)]

        def choice(on):
            return (DARK, PAPER) if on else (PANEL, INK)
        items += grid([(f"{r} Hz", lambda r=r: self.set(rate=r), *choice(r == s.rate)) for r in s.rates],
                      300, 130, 146, 56, 6)
        if len(s.rates) == 6:  # by cable
            items += grid([(str(d), lambda i=i: self.set(stage=i), *choice(i == s.stage)) for i, d in enumerate(s.dpis)],
                          300, 230, 146, 56, 6)
            for which in (0, 1):
                y = 330 + which * 76
                items += [Button(300, y, 60, 56, "<", lambda w=which: self.side(w, -1)),
                          Button(570, y, 60, 56, ">", lambda w=which: self.side(w, 1))]
        changed = s != a.stored_mouse
        items += [Button(48, 640, 300, 56, "Write to mouse" if changed else "Nothing to write",
                         a.write_mouse if changed else None, GREEN if changed else GREY, PAPER),
                  Button(1088, 640, 144, 56, "Quit", a.quit)]
        return items

    def paint(self):
        a, s = self.app, self.app.mouse
        if s is None:
            a.text(a.problem, W / 2, 300, 24, INK, "center", 1000)
            return
        a.text("Polling rate", 48, 145, 24, INK)
        if len(s.rates) == 6:
            a.text("DPI", 48, 245, 24, INK)
            for which, name in enumerate(("Right side, front", "Right side, rear")):
                b = s.buttons[which]
                a.text(name, 48, 345 + which * 76, 24, INK)
                a.text(f"F{b}" if b > 0 else "Off" if b == 0 else "Other", 465, 345 + which * 76, 26, INK, "center")
            a.text("Once a side button has an F-key, this app can't put its earlier function back.", 48, 500, 20, KEY)
        else:
            a.text("On the wireless receiver only its polling rate can change. Plug in the mouse's cable for the rest.",
                   48, 245, 22, INK, width=1180)
        a.text(f"Mouse firmware {s.version}", 48, 540, 20, KEY)

    def back(self):
        self.app.quit()


class ControllersScreen(Screen):
    title = "Controllers"
    marks = {"ok": ("Good", GREEN), "write": ("Needs a fix", RED), "skip": ("Your own mapping", CHANGED),
             "unknown": ("Not known", GREY)}

    def __init__(self, app):
        super().__init__(app)
        self.c, self.rows, self.problem, self.look_at = app.service.controllers, [], "", 0.0

    def attempt(self, action):
        try:
            return action()
        except (OSError, ParseError) as exc:
            self.app.say(f"That did not work: {exc}")
            return None

    def tick(self):
        if time.monotonic() > self.look_at:  # pads come and go
            self.refresh()

    def fix(self, replace=False):
        changed = self.attempt(lambda: self.c.apply(replace=replace, quiet=True))
        self.refresh()
        if changed:
            self.app.say("Fixed: " + ", ".join(changed) + ". Turn the controller off and on once to use it.")

    def switch(self, action):
        self.attempt(action)
        self.refresh()

    def build(self):
        a, c = self.app, self.c
        self.look_at = time.monotonic() + 3
        try:
            self.rows, self.problem = c.rows(), ""
        except (OSError, ParseError) as exc:
            self.rows, self.problem = [], f"Could not read Batocera's controller list: {exc}"
        auto, pairing = not c.is_on(c.AUTO_OFF_FLAG), c.is_on(c.PAIRING_FLAG)
        actions = {action for _model, action, _reason in self.rows}
        fix, own = "write" in actions, "skip" in actions
        return tabs(a, "controllers") + [
            Button(48, 500, 380, 56, "Fix now", self.fix if fix else None, GREEN if fix else GREY, PAPER),
            Button(440, 500, 380, 56, "Replace my own mapping", (lambda: a.ask(
                "Replace the mapping you made yourself with this app's one?", "Replace",
                lambda: self.fix(True))) if own else None, PANEL if own else GREY),
            Button(48, 570, 380, 56, f"Fix by itself: {'on' if auto else 'off'}",
                   lambda: self.switch(lambda: c.flag(c.AUTO_OFF_FLAG, auto))),
            Button(440, 570, 380, 56, f"Bluetooth pairing help: {'on' if pairing else 'off'}", lambda: a.ask(
                "Turn the pairing workaround " + ("off" if pairing else "on") + "? "
                + ("" if pairing else "Try updating Batocera first: version 44 fixed several pairing problems. ") + "Bluetooth restarts, so wireless "
                "controllers disconnect for a moment.", "Turn off" if pairing else "Turn on",
                lambda: self.switch(lambda: c.pairing(not pairing)))),
            Button(1088, 640, 144, 56, "Quit", a.quit)]

    def paint(self):
        a = self.app
        if not self.rows:
            a.text(self.problem or "No 8BitDo controller is connected. Connect one and it shows up here.",
                   48, 150, 24, INK, width=1180)
        for i, (model, action, reason) in enumerate(self.rows[:6]):
            y, (mark, color) = 120 + i * 60, self.marks[action]
            a.text(model, 48, y, 24, INK)
            a.text(mark, 420, y, 24, color)
            a.text(reason, 680, y + 3, 19, INK, width=560)
        a.text("If two controllers mix up their buttons, start one of them in D-input mode.", 48, 650, 19, KEY)

    def back(self):
        self.app.quit()


class SettingsScreen(Screen):
    title = "Settings"

    def ports(self):
        a, o = self.app, self.app.service.options
        try:
            o.set_ports(not o.ports_on())
        except OSError as exc:
            return a.say(f"That did not work: {exc}")
        self.refresh()
        a.note = "Update the gamelists (Main menu > Game settings) to see the change in Ports."

    def build(self):
        a, o = self.app, self.app.service.options
        update = a.latest and not o.managed_by()
        return tabs(a, "settings") + [
            Button(48, 130, 380, 56, f"Show in Ports: {'on' if o.ports_on() else 'off'}", self.ports),
            Button(48, 290, 380, 56, f"Update to {a.latest}" if update else "Check for updates",
                   a.update if update else a.look, GREEN if update else PANEL, PAPER if update else INK),
            Button(1088, 640, 144, 56, "Quit", a.quit)]

    def paint(self):
        a, store_name = self.app, self.app.service.options.managed_by()
        a.text("F1 > Applications always keeps 8BitBato, so you can turn this back on.", 460, 146, 20, INK, width=770)
        a.text(a.update_status, 460, 306, 20, INK, width=770)
        a.text(f"This copy came from {store_name}, which also updates and removes it." if store_name else
               "It looks in its repository for a new version each time it opens.", 48, 370, 20, KEY, width=1180)

    def back(self):
        self.app.quit()


class MessageScreen(Screen):
    def __init__(self, app, message, yes=None, action=None):
        super().__init__(app)
        self.message, self.yes, self.action = message, yes, action

    def go(self):
        self.app.pop()
        self.action()

    def build(self):
        if not self.action:
            return [Button(490, 470, 300, 60, "OK", self.app.pop, GREEN, PAPER)]
        return [Button(330, 470, 300, 60, "Cancel", self.app.pop),
                Button(650, 470, 300, 60, self.yes, self.go, RED, PAPER)]

    def paint(self):
        self.app.text(self.message, W / 2, 230, 28, INK, "center", 960)


class App:
    def __init__(self, service, size=None):
        self.service = service
        # Not pygame.init(): that also opens the sound card, which this does not need
        pygame.display.init()
        pygame.font.init()
        pygame.joystick.init()
        flags = 0 if size else pygame.FULLSCREEN
        self.window = pygame.display.set_mode(size or (0, 0), flags)
        pygame.display.set_caption("8BitBato")
        pygame.key.set_repeat()
        ww, wh = self.window.get_size()
        self.scale = min(ww / W, wh / H)
        self.ox, self.oy = (ww - W * self.scale) / 2, (wh - H * self.scale) / 2
        self.fonts: dict = {}
        self.stored = self.profile = self.mouse = self.stored_mouse = None
        self.problem = self.note = ""
        self.running, self.restart, self.kind = True, False, "keyboard"
        self.stack: list[Screen] = [KeyboardScreen(self)]
        self.pads: dict = {}
        self.axis, self.repeat_at = (0, 0), 0.0
        self.latest, self.update_status = "", f"This is version {__version__}."
        self.answer = None  # what the background update check found
        self.home()
        self.reload()

    # ---- drawing
    def rect(self, x, y, w, h):
        s = self.scale
        return pygame.Rect(round(self.ox + x * s), round(self.oy + y * s), round(w * s), round(h * s))

    def font(self, size):
        pixels = max(8, round(size * self.scale))
        if pixels not in self.fonts:
            self.fonts[pixels] = pygame.font.Font(None, round(pixels * 1.25))
        return self.fonts[pixels]

    def text(self, text, x, y, size, color, align="left", width=None):
        font, lines = self.font(size), [""]
        for word in str(text).split(" "):
            longer = f"{lines[-1]} {word}".strip()
            if width and lines[-1] and font.size(longer)[0] > width * self.scale:
                lines.append(word)
            else:
                lines[-1] = longer
        for i, line in enumerate(lines):
            image = font.render(line, True, color)
            at = image.get_rect(top=round(self.oy + (y + i * size * 1.25) * self.scale))
            if align == "center":
                at.centerx = round(self.ox + x * self.scale)
            else:
                at.left = round(self.ox + x * self.scale)
            self.window.blit(image, at)

    def fitted(self, text, size, width, color):
        while True:
            image = self.font(size).render(text, True, color)
            if image.get_width() <= width or size <= 9:
                break
            size -= 1
        if image.get_width() > width:
            image = image.subsurface((0, 0, max(1, int(width)), image.get_height()))
        return image

    def draw(self):
        screen = self.stack[-1]
        self.window.fill(CASE)
        root = len(self.stack) == 1
        for i, stripe in enumerate(STRIPES):
            pygame.draw.rect(self.window, stripe, self.rect(0, i * 4, W, 4))
        self.text("8BitBato" if root else screen.title, 48 if root else 190, 40, 32, INK)
        if root:
            self.text(f"{__version__}  unofficial, not made by 8BitDo", 200, 50, 17, KEY)
            if self.note:
                self.text(self.note, 48, 94, 20, GREEN)
        for i, b in enumerate(screen.items):
            r = self.rect(b.x, b.y, b.w, b.h)
            radius = max(2, round(7 * self.scale))
            pygame.draw.rect(self.window, b.color, r, border_radius=radius)
            if i == screen.focus:
                pygame.draw.rect(self.window, INK, r.inflate(8 * self.scale, 8 * self.scale),
                                 max(2, round(6 * self.scale)), border_radius=radius)
                pygame.draw.rect(self.window, FOCUS, r.inflate(6 * self.scale, 6 * self.scale),
                                 max(2, round(4 * self.scale)), border_radius=radius)
            image = self.fitted(b.text, b.size, r.w - 6 * self.scale, b.ink)
            lift = 10 * self.scale if b.note else 0
            self.window.blit(image, image.get_rect(center=(r.centerx, r.centery - lift)))
            if b.note:
                image = self.fitted(b.note, 15, r.w - 4 * self.scale, b.ink)
                self.window.blit(image, image.get_rect(center=(r.centerx, r.centery + 13 * self.scale)))
        screen.paint()
        pygame.display.flip()

    # ---- screens
    def push(self, screen):
        self.note = ""
        self.stack.append(screen)
        screen.refresh()

    def pop(self):
        if len(self.stack) > 1:
            self.stack.pop()
        self.stack[-1].refresh()

    def home(self):
        del self.stack[1:]
        self.note = ""
        self.stack[0].refresh()

    def say(self, message):
        self.push(MessageScreen(self, message))

    def ask(self, message, yes, action):
        self.push(MessageScreen(self, message, yes, action))

    def tab(self, kind):
        if kind != self.kind:
            self.kind = kind
            screens = {"keyboard": KeyboardScreen, "mouse": MouseScreen, "controllers": ControllersScreen,
                       "settings": SettingsScreen}
            self.stack = [screens[kind](self)]
            self.stack[0].focus = list(screens).index(kind)
            if kind in ("keyboard", "mouse") and (self.profile if kind == "keyboard" else self.mouse) is None:
                self.reload()
        self.home()

    # ---- updates
    def look(self, asked=True):
        """Ask the repository in the background, so a slow connection never holds up the window."""
        def go():
            try:
                self.answer = (self.service.options.check(), "", asked)
            except (OSError, ValueError) as exc:
                self.answer = ("", str(exc), asked)
        self.update_status = "Looking for a new version..."
        threading.Thread(target=go, daemon=True).start()

    def show_answer(self):
        (self.latest, problem, asked), self.answer = self.answer, None
        store_name = self.service.options.managed_by()
        if problem:
            self.update_status = "Could not check for updates. Is Batocera online?"
        elif not self.latest:
            self.update_status = f"Version {__version__} is the newest."
        else:
            self.update_status = f"Version {self.latest} is out. This is {__version__}."
            if store_name:
                self.note = f"Version {self.latest} is out. Update it in {store_name}."
            elif not asked and len(self.stack) == 1 and not self.dirty():
                self.ask(f"Version {self.latest} of 8BitBato is out. Update now? Your settings stay.", "Update", self.update)
        self.stack[-1].refresh()

    def update(self):
        if self.dirty():
            return self.say("You have changes that are not written yet. Write or undo them first.")
        self.window.fill(CASE)
        self.text("Updating. This can take a minute...", W / 2, 320, 30, INK, "center")
        pygame.display.flip()
        try:
            self.service.options.update()
        except OSError as exc:
            return self.say(str(exc))
        self.restart = True
        self.stop()

    # ---- devices
    def dirty(self):
        return bool(self.changes()) or self.mouse != self.stored_mouse

    def changes(self):
        if self.profile is None:
            return []
        old, new = self.stored, self.profile
        n = [s for s in set(old.bindings) | set(new.bindings) if old.bindings.get(s) != new.bindings.get(s)]
        return n + ([0] if old.name != new.name else [])

    def reload(self):
        self.problem = ""
        try:
            if self.kind == "keyboard":
                self.stored = self.profile = None
                self.stored = self.service.load("keyboard")
                self.profile = self.stored.clone()
            else:
                self.stored_mouse = self.mouse = None
                self.stored_mouse = self.mouse = self.service.load("mouse")
        except (OSError, ValueError) as exc:
            self.problem = str(exc)
        self.home()

    def revert(self):
        self.profile = self.stored.clone()
        self.home()

    def write(self):
        new = self.profile.clone()
        new.name = new.name or store.DEFAULT_NAME
        try:
            self.stored = self.service.save_keyboard(new, self.stored)
        except (OSError, ValueError) as exc:
            # Keep the edits, but look again at what the keyboard holds now
            message = str(exc)
            try:
                self.stored = self.service.load("keyboard")
            except (OSError, ValueError):
                self.stored = self.profile = None
                self.problem = message
            return self.say(message)
        self.profile = self.stored.clone()
        self.home()
        self.note = "Written and checked. Turn the heart light on to use it."

    def erase(self):
        try:
            self.stored = self.service.erase_keyboard()
        except (OSError, ValueError) as exc:
            return self.say(str(exc))
        self.profile = self.stored.clone()
        self.home()
        self.note = "The keyboard is back to normal."

    def write_mouse(self):
        try:
            self.stored_mouse = self.mouse = self.service.save_mouse(self.mouse)
        except (OSError, ValueError) as exc:
            message = str(exc)
            self.reload()
            return self.say(message)
        self.home()
        self.note = "Written and checked."

    def quit(self):
        if self.dirty():
            self.ask("Quit without writing your changes?", "Quit", self.stop)
        else:
            self.stop()

    def stop(self):
        self.running = False

    # ---- input
    def move(self, dx, dy):
        """To the nearest button in that direction, preferring ones straight ahead."""
        screen = self.stack[-1]
        if not screen.items:
            return
        a = screen.items[screen.focus]
        best = None
        for i, b in enumerate(screen.items):
            if i == screen.focus:
                continue
            if dx:
                ahead = b.x - (a.x + a.w) if dx > 0 else a.x - (b.x + b.w)
                aside = max(0, b.y - (a.y + a.h), a.y - (b.y + b.h)) or \
                    abs((a.y + a.h / 2) - (b.y + b.h / 2)) * .1
                overlap = b.y < a.y + a.h and a.y < b.y + b.h
            else:
                ahead = b.y - (a.y + a.h) if dy > 0 else a.y - (b.y + b.h)
                aside = max(0, b.x - (a.x + a.w), a.x - (b.x + b.w)) or \
                    abs((a.x + a.w / 2) - (b.x + b.w / 2)) * .1
                overlap = b.x < a.x + a.w and a.x < b.x + b.w
            if ahead < -1:
                continue
            score = ahead + aside * 3 + (0 if overlap else 40)
            if best is None or score < best[0]:
                best = (score, i)
        if best:
            screen.focus = best[1]

    def press(self):
        screen = self.stack[-1]
        if screen.items and screen.items[screen.focus].action:
            screen.items[screen.focus].action()

    def hit(self, pos):
        for i, b in enumerate(self.stack[-1].items):
            if self.rect(b.x, b.y, b.w, b.h).collidepoint(pos):
                return i
        return None

    def add_pad(self, index):
        from pygame._sdl2 import controller
        try:
            if controller.is_controller(index):
                pad = controller.Controller(index)
                self.pads[pad.as_joystick().get_instance_id()] = (pad, True)
            else:
                pad = pygame.joystick.Joystick(index)
                self.pads[pad.get_instance_id()] = (pad, False)
        except (pygame.error, AttributeError):
            pass

    def handle(self, event):
        t = event.type
        if t == pygame.QUIT:
            self.stop()
        elif t == pygame.JOYDEVICEADDED:
            self.add_pad(event.device_index)
        elif t == pygame.JOYDEVICEREMOVED:
            self.pads.pop(event.instance_id, None)
        elif t == pygame.MOUSEMOTION:
            i = self.hit(event.pos)
            if i is not None:
                self.stack[-1].focus = i
        elif t == pygame.MOUSEBUTTONDOWN and event.button == 1:
            i = self.hit(event.pos)
            if i is not None:
                self.stack[-1].focus = i
                self.press()
        elif t == pygame.MOUSEBUTTONDOWN and event.button == 3:
            self.stack[-1].back()
        elif t == pygame.CONTROLLERBUTTONDOWN:
            directions = {11: (0, -1), 12: (0, 1), 13: (-1, 0), 14: (1, 0)}
            if event.button in directions:
                self.move(*directions[event.button])
            elif event.button == 0:
                self.press()
            elif event.button == 1:
                self.stack[-1].back()
        elif t == pygame.CONTROLLERAXISMOTION and event.axis in (0, 1):
            self.stick(event.axis, event.value / 32768)
        elif t in (pygame.JOYBUTTONDOWN, pygame.JOYHATMOTION, pygame.JOYAXISMOTION):
            if self.pads.get(event.instance_id, (None, True))[1]:
                return  # already heard as a controller
            if t == pygame.JOYBUTTONDOWN and event.button in (0, 1):
                self.press() if event.button == 0 else self.stack[-1].back()
            elif t == pygame.JOYHATMOTION and any(event.value):
                self.move(event.value[0], 0 if event.value[0] else -event.value[1])
            elif t == pygame.JOYAXISMOTION and event.axis in (0, 1):
                self.stick(event.axis, event.value)
        elif self.stack[-1].event(event):
            pass
        elif t == pygame.KEYDOWN:
            directions = {pygame.K_UP: (0, -1), pygame.K_DOWN: (0, 1), pygame.K_LEFT: (-1, 0), pygame.K_RIGHT: (1, 0)}
            if event.key in directions:
                self.move(*directions[event.key])
            elif event.key in (pygame.K_RETURN, pygame.K_KP_ENTER, pygame.K_SPACE):
                self.press()
            elif event.key == pygame.K_ESCAPE:
                self.stack[-1].back()

    def stick(self, axis, value):
        way = 0 if abs(value) < .5 else 1 if value > 0 else -1
        new = (way, self.axis[1]) if axis == 0 else (self.axis[0], way)
        if new != self.axis:
            self.axis, self.repeat_at = new, time.monotonic() + .4
            if way:
                self.move(way if axis == 0 else 0, way if axis == 1 else 0)

    def step(self):
        for event in pygame.event.get():
            self.handle(event)
            if not self.running:
                return
        if any(self.axis) and time.monotonic() > self.repeat_at:
            self.repeat_at = time.monotonic() + .13
            self.move(self.axis[0], 0 if self.axis[0] else self.axis[1])
        self.stack[-1].tick()
        if self.answer:
            self.show_answer()
        self.draw()

    def run(self):
        from pygame._sdl2 import controller
        controller.init()
        self.look(asked=False)
        clock = pygame.time.Clock()
        while self.running:
            self.step()
            clock.tick(30)


def main(service) -> int:
    app = App(service)
    try:
        app.run()
    finally:
        pygame.quit()
    if app.restart:
        service.options.restart()
    return 0
