# For the BUA and SBUA app lists

The installer and uninstaller ask nothing, end with an error code when they fail, and never stop EmulationStation
themselves. A copy installed from a store is marked in `managed-by`, and the app then leaves updating to that store.

**SBUA** compares the date of the script its list points at, so point it straight at this repository. `install.sh`
changes with every version.

```json
{
  "name": "8BitBato",
  "description": "Settings and fixes for 8BitDo keyboards, mice and controllers.",
  "categories": ["Utilities"],
  "install": "curl -L https://raw.githubusercontent.com/rmach89/8BitBato/main/install.sh | bash",
  "uninstall": "curl -Ls https://raw.githubusercontent.com/rmach89/8BitBato/main/uninstall.sh | bash",
  "added": "YYYY-MM-DD"
}
```

**BUA** compares GitHub releases, which it finds through the installers in its own repository. Copy `8bitbato.sh` and
`8bitbato_uninstall.sh` to an `8bitbato/` folder there and use the same entry with these two lines, in both
`app/apps_x86.json` and `app/apps_arm64.json`:

```json
  "install": "curl -L https://github.com/batocera-unofficial-addons/batocera-unofficial-addons/raw/refs/heads/main/8bitbato/8bitbato.sh | bash",
  "uninstall": "curl -Ls https://github.com/batocera-unofficial-addons/batocera-unofficial-addons/raw/refs/heads/main/8bitbato/8bitbato_uninstall.sh | bash",
```
