# SPDX-License-Identifier: GPL-3.0-or-later
"""Send to the developer: what a report holds, and sending it.

A small relay (relay/ in github.com/rmach89/ps5bato) turns a report into a public issue on this app's repository, so
nobody needs a GitHub account. Key mappings, macros and names are never in a report: a macro can hold a password.
"""
from __future__ import annotations

import json
import os
import platform
import re
import time
import traceback
import urllib.error
import urllib.request
from pathlib import Path

from . import __version__, controllers, hidraw, options

RELAY = os.environ.get("EIGHTBITBATO_RELAY", "https://ps5bato-log-relay.rmachnowski2000.workers.dev/")
CRASH = options.USERDATA / "system/logs/8bitbato-crash.log"
SERVICE = Path("/var/log/eightbitbato.log")
BATOCERA = Path("/usr/share/batocera/batocera.version")
MAX_WORDS = 1000
# What a report is about, and what its title starts with
KINDS = {"Something is wrong": "", "I tested this: it works": "Test (works): ",
         "I tested this: not right": "Test (not right): "}


class NotReady(OSError):
    """The relay runs, but doesn't take this app's reports (yet)."""


def hide(text: str) -> str:
    """Blanks what could point to a person, as a report is public."""
    text = re.sub(r"[^\S\n\t]|[\x00-\x08\x0e-\x1f\x7f]", " ", text)
    text = re.sub(r"(?<![0-9A-Fa-f])(?:[0-9A-Fa-f]{2}[:_-]){5}[0-9A-Fa-f]{2}(?![0-9A-Fa-f])", "[address]", text)
    text = re.sub(r"\b(?:\d{1,3}\.){3}\d{1,3}\b", "[address]", text)
    text = re.sub(r"[\w.+-]+@[\w-]+\.[\w.-]+", "[email]", text)
    return re.sub(r"(?i)\b(token|password|passwd|secret|api_?key)(\s*[=:]\s*)\S+", r"\1\2[hidden]", text)


def tail(path: Path, limit: int) -> str:
    try:
        text = path.read_bytes()[-limit:].decode("utf-8", "replace").strip()
    except OSError:
        return ""
    return hide(text)


def crashed() -> None:
    """Keeps the error that closed the window, for the next report."""
    try:
        CRASH.parent.mkdir(parents=True, exist_ok=True)
        CRASH.write_text(f"{time.strftime('%Y-%m-%d %H:%M')}, version {__version__}\n{traceback.format_exc()}",
                         encoding="utf-8")
    except OSError:
        pass


def gather(topic: str, what: str, kind: str = "Something is wrong") -> dict:
    """Everything that would be sent. The window shows it before anything leaves."""
    try:
        batocera = BATOCERA.read_text(encoding="utf-8").strip()
    except OSError:
        batocera = "version not found"
    store = options.managed_by()
    system = [f"8BitBato {__version__}" + (f" from {store}" if store else ""), f"Batocera {batocera}",
              f"Linux {platform.release()} {platform.machine()}"]
    system += [f"Retro {d.kind} by {d.link} (2dc8:{d.product})" for d in hidraw.discover()]
    try:
        pads = controllers.report_text()
    except Exception as exc:  # a damaged controller list is itself worth reporting
        pads = f"Could not be read: {type(exc).__name__}: {exc}"
    logs = [("Controllers", hide(pads)[:12000]), ("Last crash", tail(CRASH, 6000)),
            ("Background service", tail(SERVICE, 4000)), ("Last update", tail(options.LOG, 4000))]
    what = hide(what.strip())[:MAX_WORDS]
    return {"summary": f"{KINDS[kind]}{topic}: {' '.join(what.split())}"[:80], "what": what, "system": hide("\n".join(system)),
            "logs": [{"name": name, "text": text} for name, text in logs if text]}


def preview(report: dict) -> str:
    parts = [f"Title: {report['summary']}", "", "What happened:", report["what"], "", "This computer:", report["system"]]
    for log in report["logs"]:
        parts += ["", f"{log['name']}:", log["text"]]
    return "\n".join(parts)


def _ask(address: str, data: bytes | None = None) -> dict:
    request = urllib.request.Request(address, data=data, headers={
        "Content-Type": "application/json", "X-8BitBato": "log-1", "User-Agent": "8bitbato"})
    with urllib.request.urlopen(request, timeout=30) as answer:
        found = json.loads(answer.read(1 << 16))
    if not isinstance(found, dict):
        raise ValueError("not an answer from the relay")
    return found


def check() -> None:
    """Raises NotReady while the relay doesn't take these reports, OSError without internet."""
    try:
        ready = _ask(RELAY.rstrip("/") + "/8bitbato/ready").get("ready")
    except (urllib.error.HTTPError, ValueError):  # a relay that doesn't know this app answers with plain text
        ready = False
    if ready is not True:
        raise NotReady("Sending isn't available yet. Nothing was sent.")


def send(report: dict) -> str:
    """Returns the address of the public report."""
    try:
        return str(_ask(RELAY, json.dumps(report).encode()).get("url", ""))
    except urllib.error.HTTPError as exc:
        try:
            reason = json.loads(exc.read(1 << 16)).get("error")
        except (ValueError, OSError, AttributeError):
            reason = None
        raise OSError(f"It was not sent. {reason or f'The relay answered with error {exc.code}.'}") from None
    except (OSError, ValueError):
        raise OSError("No answer came back, so it may not have been sent. Check the internet connection.") from None
