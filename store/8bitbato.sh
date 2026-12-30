#!/bin/bash
# Installs 8BitBato: settings and fixes for 8BitDo keyboards, mice and controllers.
# https://github.com/rmach89/8BitBato
# Its installer goes to /userdata/system/add-ons/8BitBato, asks nothing, and reports its version to the Updater.
installer=$(mktemp)
curl -fsSL "https://github.com/rmach89/8BitBato/releases/latest/download/install.sh" -o "$installer" \
    || { echo "The download failed."; rm -f "$installer"; exit 1; }
bash "$installer"
code=$?
rm -f "$installer"
exit $code
