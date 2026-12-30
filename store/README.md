# For BUA and SBUA

    python3 store/add_to_store.py <checkout of BUA or SBUA>

adds the app to that store, ready to look over and send as a pull request. Use an up-to-date checkout: it needs the
updater both stores got in December 2026 (`app/updater/`).

How it follows their rules:

- **App list** (`app/apps_x86.json`, and `app/apps_arm64.json` in BUA): name, description, a category both stores have,
  installer and uninstaller. SBUA also wants the date it was added.
- **Updates** (`app/updater/sources.json`): `github rmach89/8BitBato`, the latest release. Each new `VERSION` here makes
  a release, and the store then offers it by itself. Nothing in the store has to change.
- **The installer** asks nothing, ends with an error code when it fails, keeps settings when run again, and never
  touches `custom.sh` or stops EmulationStation itself.
- **The uninstaller** removes the add-on, its service, and its F1 and Ports entries.
- A copy from a store is marked in `managed-by`. The app still looks for new versions when it opens, but sends you to
  that store instead of updating itself.
