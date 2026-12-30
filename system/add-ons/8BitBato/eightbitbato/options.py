# SPDX-License-Identifier: GPL-3.0-or-later
"""The Ports switch, and updates from the project's repository."""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
import tempfile
import urllib.request
from pathlib import Path

from . import __version__

USERDATA = Path(os.environ.get("USERDATA", "/userdata"))
ADDON = Path(__file__).resolve().parent.parent
PORT = USERDATA / "roms/ports/8BitBato.sh"
PORTS_OFF = USERDATA / "system/configs/8bitbato/ports-off"  # install.sh looks at it too
LOG = USERDATA / "system/logs/8bitbato-update.log"
INSTALLER = os.environ.get("EIGHTBITBATO_INSTALLER",
                           "https://raw.githubusercontent.com/rmach89/8BitBato/main/install.sh")


def ports_on() -> bool:
    return not PORTS_OFF.exists()


def set_ports(on: bool) -> None:
    """F1 > Applications always keeps its entry, so the app can't be locked out."""
    PORT.unlink(missing_ok=True)
    if on:
        PORTS_OFF.unlink(missing_ok=True)
        PORT.parent.mkdir(parents=True, exist_ok=True)
        source = ADDON / "links/8BitBato.sh"
        try:
            PORT.symlink_to(source)
        except OSError:  # the drive can't hold links
            shutil.copy(source, PORT)
    else:
        PORTS_OFF.parent.mkdir(parents=True, exist_ok=True)
        PORTS_OFF.touch()


def managed_by() -> str:
    """The store (BUA or SBUA) that installed this copy and so updates it, or ''."""
    try:
        return (ADDON / "managed-by").read_text(encoding="utf-8").strip()
    except OSError:
        return ""


def fetch() -> tuple[str, bytes]:
    with urllib.request.urlopen(INSTALLER, timeout=15) as answer:
        script = answer.read(1 << 20)
    found = re.search(rb'^VERSION="(\d+(?:\.\d+)*)"', script, re.M)
    if not found or not script.endswith(b"( main )\n"):
        raise OSError("The repository sent something unexpected.")
    return found[1].decode(), script


def newer(version: str) -> bool:
    def numbers(text):
        return [int(n) for n in text.split(".")]
    return numbers(version) > numbers(__version__)


def check() -> str:
    """The newer version in the repository, or ''. Raises OSError without internet."""
    version = fetch()[0]
    return version if newer(version) else ""


def update() -> None:
    """Runs the repository's installer. Settings stay."""
    if managed_by():
        raise OSError(f"This copy came from {managed_by()}. Update it there.")
    script = fetch()[1]
    LOG.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as folder, LOG.open("wb") as log:
        path = Path(folder) / "install.sh"
        path.write_bytes(script)
        try:
            code = subprocess.run(["bash", str(path)], stdin=subprocess.DEVNULL, stdout=log,
                                  stderr=subprocess.STDOUT, timeout=600).returncode
        except subprocess.TimeoutExpired:
            code = -1
    if code:
        raise OSError(f"The update failed. Details are in {LOG}.")


def restart() -> None:
    os.execv(sys.executable, [sys.executable, str(ADDON / "8bitbato")])
