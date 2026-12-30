#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Adds 8BitBato to a checkout of BUA or SBUA:   python3 store/add_to_store.py <checkout>

Copies the two scripts and adds the app to each app list and its update sources, the way both stores ask for.
It changes files only; nothing is committed or sent.
"""
import datetime
import json
import sys
from pathlib import Path

HERE, NAME = Path(__file__).resolve().parent, "8BitBato"
root = Path(sys.argv[1])
config = json.loads((root / "app/updater/config.json").read_text(encoding="utf-8"))
repo = config["repo"]
store = "SBUA" if repo.endswith("/sbua") else "BUA"


def insert(path, end, line):
    """Adds a last entry to the "apps" of a list, leaving every other line as it is."""
    text = (root / path).read_text(encoding="utf-8").rstrip()
    if NAME in json.loads(text)["apps"] or f'"name": "{NAME}"' in text:
        sys.exit(f"{path} already has {NAME}.")
    assert text.endswith(end), f"{path} does not end the way this script expects."
    text = text[:-len(end)] + ",\n" + line + end + "\n"
    json.loads(text)
    (root / path).write_text(text, encoding="utf-8")


def app_entry():
    raw = f"https://github.com/{repo}/raw/refs/heads/main/8bitbato"
    entry = {"name": NAME, "description": "Settings and fixes for 8BitDo keyboards, mice and controllers.",
             "categories": ["System Utilities"],
             "install": f"curl -L {raw}/8bitbato.sh | bash",
             "uninstall": f"curl -Ls {raw}/8bitbato_uninstall.sh | bash"}
    if store == "SBUA":  # its What's New tab
        entry["added"] = datetime.date.today().isoformat()
    return "\n".join("    " + line for line in json.dumps(entry, indent=2).splitlines())


(root / "8bitbato").mkdir(exist_ok=True)
for script in ("8bitbato.sh", "8bitbato_uninstall.sh"):
    (root / "8bitbato" / script).write_text(
        (HERE / "8bitbato" / script).read_text(encoding="utf-8").replace("@STORE@", store), encoding="utf-8")
for item in config["lists"]:
    insert(item["apps"], "\n  ]\n}", app_entry())
    insert(item["sources"], "\n  }\n}", f'    "{NAME}": ["github rmach89/8BitBato"]')
print(f"Added {NAME} to {store}.")
