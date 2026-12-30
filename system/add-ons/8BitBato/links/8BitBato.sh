#!/bin/bash
# SPDX-License-Identifier: GPL-3.0-or-later
# Opens 8BitBato from EmulationStation's Ports.
USERDATA="${USERDATA:-/userdata}"
mkdir -p "$USERDATA/system/logs"
exec python3 "$USERDATA/system/add-ons/8BitBato/8bitbato" > "$USERDATA/system/logs/8bitbato.log" 2>&1
