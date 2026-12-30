#!/bin/bash
# SPDX-License-Identifier: GPL-3.0-or-later
# Removes 8BitBato. Saved profiles and backups stay in /userdata/system/configs/8bitbato.
# What is stored on the keyboard stays there too. Controller profiles it wrote are taken out.
# It asks nothing and works through curl | bash, so BUA and SBUA can run it.
USERDATA="${USERDATA:-/userdata}"
DEST="$USERDATA/system/add-ons/8BitBato"
CONFIG="$USERDATA/system/configs/8bitbato"
if command -v batocera-services >/dev/null 2>&1; then
    batocera-services stop eightbitbato
    batocera-services disable eightbitbato
fi
if [[ -f "$DEST/8bitbato" ]]; then
    if [[ -f "$CONFIG/controllers/pairing-fix" ]]; then python3 "$DEST/8bitbato" controllers pairing off; fi
    python3 "$DEST/8bitbato" controllers remove
fi
rm -f "$USERDATA/system/services/eightbitbato" "$USERDATA/roms/ports/8BitBato.sh" "$CONFIG/ports-off"
rm -rf "$DEST"
[[ ! -e "$DEST" ]] || { echo "ERROR: could not remove $DEST" >&2; exit 1; }
echo "8BitBato is removed. Your saved profiles are still in $CONFIG."
case "$(type -P killall)" in */bua_bin.*) killall -9 emulationstation ;; esac  # a store: only offers a restart
exit 0
