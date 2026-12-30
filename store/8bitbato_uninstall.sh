#!/bin/bash
# Removes 8BitBato. Saved keyboard profiles stay in /userdata/system/configs/8bitbato.
curl -fsSL "https://raw.githubusercontent.com/rmach89/8BitBato/main/uninstall.sh" | bash
exit "${PIPESTATUS[1]}"
