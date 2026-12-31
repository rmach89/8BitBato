#!/bin/bash
# SPDX-License-Identifier: GPL-3.0-or-later
# Installs (or updates) 8BitBato on Batocera. From GitHub:
#   curl -fsSL https://raw.githubusercontent.com/rmach89/8BitBato/main/install.sh | bash
# or, from an unzipped copy:  bash install.sh
# It asks nothing, and ends with an error code when it fails, so BUA and SBUA can run it too.
VERSION="0.4.4"  # the app and the stores read this to see if there is an update
USERDATA="${USERDATA:-/userdata}"
PACKAGE="${PACKAGE_URL:-https://codeload.github.com/rmach89/8BitBato/tar.gz/refs/heads/main}"
DEST="$USERDATA/system/add-ons/8BitBato"
CONFIG="$USERDATA/system/configs/8bitbato"
SERVICES="$USERDATA/system/services"
PORTS="$USERDATA/roms/ports"

fail() { echo "ERROR: $*" >&2; exit 1; }
service() { if command -v batocera-services >/dev/null 2>&1; then batocera-services "$@"; fi; }

# Everything stays in the add-on's folder; Batocera finds it through links. The service makes the
# ones under /usr. A drive that can't hold links (exFAT, NTFS) gets a copy instead.
place() {
    rm -f "$2"
    ln -s "$1" "$2" 2>/dev/null || cp "$1" "$2"
}

# BUA and SBUA put their own killall first in PATH while they run an installer. Their command-line
# versions don't, so the programs that started this one are looked at too.
in_store() { case "$(type -P killall || true)" in */bua_bin.*) return 0 ;; esac; return 1; }
store_name() {
    local pid=$PPID line
    while [[ "$pid" =~ ^[0-9]+$ ]] && (( pid > 1 )); do
        line="$(tr '\0' ' ' < "/proc/$pid/cmdline" 2>/dev/null || true)"
        case "$line" in
            *SBUA.sh*|*KevoBato/sbua*|*/sbua\ *) echo SBUA; return ;;
            */BUA.sh*|*/BUA_arm64.sh*|*batocera-unofficial-addons/main/app*|*BatoceraUnofficialAdd[Oo]ns*|*/bua\ *) echo BUA; return ;;
        esac
        pid="$(sed -n 's/^PPid:[[:space:]]*//p' "/proc/$pid/status" 2>/dev/null || true)"
    done
    if in_store; then echo "BUA or SBUA"; fi
}

migrate() {
    # This app was called Retro Keys for a short while: keep its profiles, remove the rest.
    local old="$USERDATA/system/add-ons/RetroKeys" pads="$USERDATA/system/8bitdo-pads" f
    if [[ -f "$old/retro-keys" ]]; then
        if [[ -d "$USERDATA/system/configs/retrokeys" && ! -e "$CONFIG" ]]; then
            mv "$USERDATA/system/configs/retrokeys" "$CONFIG"
        fi
        bash "$old/uninstall.sh" >/dev/null 2>&1 || true
        echo "Replaced the earlier Retro Keys version."
    fi
    # The controller fixes were a separate add-on: keep what it remembers, remove the rest.
    # Without its state file, the profiles it wrote would look like mappings you made yourself.
    if [[ -f "$pads/pads8bitdo.py" ]]; then
        service stop pads_8bitdo || true
        service disable pads_8bitdo || true
        mkdir -p "$CONFIG/controllers"
        for f in state.json es_input.cfg.before pairing-fix; do
            if [[ -e "$pads/$f" && ! -e "$CONFIG/controllers/$f" ]]; then cp -p "$pads/$f" "$CONFIG/controllers/$f"; fi
        done
        rm -f "$SERVICES/pads_8bitdo"
        rm -rf "$pads"
        echo "Replaced the separate controller add-on."
    fi
}

main() {
    set -euo pipefail
    [[ -d "$USERDATA/system" ]] || fail "Run this on Batocera ($USERDATA/system was not found)."
    python3 -c 'import sys; sys.exit(sys.version_info < (3, 10))' || fail "This needs Python 3.10 or newer."

    local here store new_port=''
    here="$(cd "$(dirname "${BASH_SOURCE[0]:-.}")" && pwd)"
    if [[ ! -f "${BASH_SOURCE[0]:-}" || ! -f "$here/system/add-ons/8BitBato/8bitbato" ]]; then  # run on its own: fetch the rest
        here="$(mktemp -d)"
        # shellcheck disable=SC2064
        trap "rm -rf '$here'" EXIT
        echo "Downloading 8BitBato..."
        curl -fsSL --retry 3 --connect-timeout 20 "$PACKAGE" -o "$here/package.tar.gz" || fail "The download failed."
        tar -xzf "$here/package.tar.gz" --strip-components=1 -C "$here" || fail "The download is damaged."
    fi
    [[ -f "$here/system/add-ons/8BitBato/8bitbato" ]] || fail "The package is incomplete. Download it again."
    python3 -c 'import pygame' >/dev/null 2>&1 \
        || echo "Note: pygame is missing on this Batocera, so the window won't open. The commands still work."

    migrate
    if [[ -e "$SERVICES/eightbitbato" ]]; then service stop eightbitbato || true; fi  # so the new version is the one that runs

    mkdir -p "$(dirname "$DEST")" "$SERVICES"
    rm -rf "$DEST.new"
    cp -r "$here/system/add-ons/8BitBato" "$DEST.new"
    cp "$here/LICENSE" "$here/uninstall.sh" "$DEST.new/"
    chmod +x "$DEST.new/8bitbato" "$DEST.new"/links/*
    # Installed from a store: that store updates and removes it, and the app leaves it to that.
    store="${EIGHTBITBATO_STORE:-$(store_name)}"
    if [[ -n "$store" ]]; then echo "$store" > "$DEST.new/managed-by"; fi
    rm -rf "$DEST"
    mv "$DEST.new" "$DEST"

    place "$DEST/links/eightbitbato" "$SERVICES/eightbitbato"
    mkdir -p "$PORTS" 2>/dev/null || true  # may be a link to a drive that is unplugged
    if [[ -d "$PORTS" && ! -e "$CONFIG/ports-off" ]]; then
        if [[ ! -e "$PORTS/8BitBato.sh" ]]; then new_port=1; fi
        place "$DEST/links/8BitBato.sh" "$PORTS/8BitBato.sh"
    fi
    service enable eightbitbato
    service start eightbitbato

    if declare -F bua_register >/dev/null 2>&1; then  # tells BUA's Updater which version this is
        bua_register "v$VERSION" "github_release" "rmach89" "8BitBato" "custom" "" "" "" "v$VERSION" || true
    fi
    echo "8BitBato $VERSION is installed."
    if [[ -n "$new_port" ]]; then curl -s -m 5 http://127.0.0.1:1234/reloadgames >/dev/null 2>&1 || true; fi  # shows the Ports entry
    echo "Open it from F1 > Applications, or from Ports."
    echo "If it isn't in Ports yet: Main menu > Game settings > Update gamelists."
    # In a store this only makes it offer to restart EmulationStation when it closes.
    if in_store; then killall -9 emulationstation || true; fi
}
( main )
