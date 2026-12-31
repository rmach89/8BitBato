#!/bin/bash
# SPDX-License-Identifier: GPL-3.0-or-later
# Installs, updates and removes 8BitBato in a pretend Batocera, the way a person, BUA and SBUA do.
#   bash tests/test_install.sh
set -uo pipefail
REPO="$(cd "$(dirname "$0")/.." && pwd)"
T="$(mktemp -d)"
trap 'kill $(cat "$T/run/eightbitbato.pid" 2>/dev/null) 2>/dev/null; rm -rf "$T"' EXIT
export USERDATA="$T/userdata" APPS_SYS="$T/apps" BIN_SYS="$T/bin" RUN_DIR="$T/run" LOG_DIR="$T/log" PADS8BITDO_ROOT="$T"
mkdir -p "$USERDATA/system/services" "$USERDATA/roms" "$APPS_SYS" "$BIN_SYS" "$RUN_DIR" "$LOG_DIR" "$T/tools" "$T/proc/bus/input" "$T/pack"
: > "$T/proc/bus/input/devices"
cat > "$T/tools/batocera-services" <<'S'
#!/bin/bash
echo "$*" >> "$RUN_DIR/calls"
f="$USERDATA/system/services/$2"
case "$1" in start|stop|status) [[ -f "$f" ]] && bash "$f" "$1" ;; esac
exit 0
S
chmod +x "$T/tools/batocera-services"
# EmulationStation's address, so that a test never talks to a real one
cat > "$T/tools/curl" <<S
#!/bin/bash
case "\$*" in *127.0.0.1:1234*) echo x >> "$T/reloads" ;; *) exec $(type -P curl) "\$@" ;; esac
S
chmod +x "$T/tools/curl"
export PATH="$T/tools:$PATH"
cp -r "$REPO" "$T/pack/8BitBato-main"
tar -czf "$T/pack.tar.gz" -C "$T/pack" 8BitBato-main
export PACKAGE_URL="file://$T/pack.tar.gz"
APP="$USERDATA/system/add-ons/8BitBato"; CONF="$USERDATA/system/configs/8bitbato"; PORT="$USERDATA/roms/ports/8BitBato.sh"
n=0
ok() { n=$((n + 1)); if "${@:2}"; then echo "ok   $1"; else echo "FAIL $1"; exit 1; fi; }
not() { ! "$@"; }
status() { [[ "$(batocera-services status eightbitbato)" == "$1" ]]; }

# what earlier versions left behind
mkdir -p "$USERDATA/system/8bitdo-pads" "$USERDATA/system/add-ons/RetroKeys" "$USERDATA/system/configs/retrokeys/profiles"
touch "$USERDATA/system/8bitdo-pads/pads8bitdo.py" "$USERDATA/system/add-ons/RetroKeys/retro-keys" "$USERDATA/system/configs/retrokeys/profiles/a.json" "$USERDATA/system/services/pads_8bitdo"
echo '{"x": "y"}' > "$USERDATA/system/8bitdo-pads/state.json"
echo 'rm -rf "$USERDATA/system/add-ons/RetroKeys"' > "$USERDATA/system/add-ons/RetroKeys/uninstall.sh"

ok "curl | bash" bash -o pipefail -c "cat '$REPO/install.sh' | bash > '$T/out' 2>&1"
ok "asks for a new Ports list once" test "$(wc -l < "$T/reloads")" = 1
ok "keeps Retro Keys profiles" test -f "$CONF/profiles/a.json"
ok "keeps the controller add-on's memory" grep -q y "$CONF/controllers/state.json"
ok "removes the earlier add-ons" not ls "$USERDATA/system/8bitdo-pads" "$USERDATA/system/add-ons/RetroKeys" "$USERDATA/system/services/pads_8bitdo" 2>/dev/null
ok "service is a link" test -L "$USERDATA/system/services/eightbitbato"
ok "service runs" status started
ok "F1 link" test "$(readlink "$APPS_SYS/8bitbato.desktop")" = "$APP/links/8bitbato.desktop"
ok "command link works" bash -c "'$BIN_SYS/8bitbato' --help | grep -q unofficial"
ok "Ports link" test -L "$PORT"
ok "not marked as from a store" test ! -e "$APP/managed-by"
ok "ports off" bash -c "'$BIN_SYS/8bitbato' ports off | grep -q off"
ok "Ports entry is gone" test ! -e "$PORT"
first="$(cat "$RUN_DIR/eightbitbato.pid")"
ok "installing again" bash -c "bash '$REPO/install.sh' > '$T/out' 2>&1"
ok "and does not ask again" test "$(wc -l < "$T/reloads")" = 1
ok "Ports stays off" test ! -e "$PORT"
ok "F1 stays" test -L "$APPS_SYS/8bitbato.desktop"
gone() { local s; s="$(sed -n "s/^State:[[:space:]]*//p" "/proc/$1/status" 2>/dev/null)"; [[ -z "$s" || "$s" == Z* ]]; }  # a zombie has ended too
ok "the old service process ended" gone "$first"
ok "ports on" bash -c "'$BIN_SYS/8bitbato' ports on | grep -q on"
ok "Ports entry is back" test -f "$PORT"
batocera-services stop eightbitbato
ok "stop removes its links" not ls "$APPS_SYS/8bitbato.desktop" "$BIN_SYS/8bitbato" 2>/dev/null
ok "status stopped" status stopped
batocera-services start eightbitbato
ok "a boot puts the links back" test -L "$APPS_SYS/8bitbato.desktop"

# the way the stores do it: their shims first in PATH, the script sourced in a subshell
in_store() {
    echo 'bash "${0%/*}/job.sh" "$1"; exit $?' > "$T/SBUA.sh"  # the store, which starts a shell for each job
    cat > "$T/job.sh" <<S
B=\$(mktemp -d /tmp/bua_bin.XXXX); trap 'rm -rf "\$B"' EXIT
printf '#!/bin/sh\ntouch "$T/es-deferred"\n' > "\$B/killall"; chmod +x "\$B/killall"; export PATH="\$B:\$PATH"
bua_register() { echo "\$*" > "$T/registered"; }; export -f bua_register
TMPSCRIPT=\$(mktemp); cat "\$1" > "\$TMPSCRIPT"; ( source "\$TMPSCRIPT" ); rc=\$?; rm -f "\$TMPSCRIPT"; exit \$rc
S
    bash "$T/SBUA.sh" "$1" > "$T/out" 2>&1 < /dev/null
}
ok "installs from a store" in_store "$REPO/install.sh"
ok "remembers which store" grep -qx SBUA "$APP/managed-by"
ok "tells the store its version" grep -q '^v[0-9.]* github_release rmach89 8BitBato custom' "$T/registered"
ok "only asks for the restart" test -e "$T/es-deferred"
ok "a store can name itself" bash -c "EIGHTBITBATO_STORE=BUA bash '$REPO/install.sh' > /dev/null 2>&1 && grep -qx BUA '$APP/managed-by'"
ok "a bad download fails in a store" not env PACKAGE_URL="file://$T/none" bash -c "$(declare -f in_store); T='$T'; in_store '$REPO/install.sh'"
ok "and leaves the installed copy" test -x "$APP/8bitbato"
ok "installing by hand takes it back" bash -c "bash '$REPO/install.sh' > /dev/null 2>&1 && test ! -e '$APP/managed-by'"
ok "a store can remove it" in_store "$REPO/uninstall.sh"
ok "nothing is left but the settings" test -z "$(ls "$PORT" "$APP" "$USERDATA/system/services" "$APPS_SYS" "$BIN_SYS" 2>/dev/null | grep -v :$)"
ok "profiles are kept" test -f "$CONF/profiles/a.json"
ok "removing twice is fine" bash "$REPO/uninstall.sh"
echo "$n checks passed"
