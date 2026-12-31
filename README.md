# 8BitBato for Batocera

<img src="system/add-ons/8BitBato/assets/icon.png" alt="8BitBato icon" width="160">

Settings and fixes for 8BitDo keyboards, mice and controllers on Batocera, without Windows.
Unofficial: not made or endorsed by 8BitDo.

## Install

Open a terminal on Batocera (F1 > Applications > xterm, or SSH) and run this one line:

```bash
curl -fsSL https://raw.githubusercontent.com/rmach89/8BitBato/main/install.sh | bash
```

That one script installs everything and asks nothing. It needs internet, and Python 3.10 or newer, which it checks for.
You can also download [install.sh](https://raw.githubusercontent.com/rmach89/8BitBato/main/install.sh) and run
`bash install.sh`; it fetches the rest itself.

**Open it** from F1 > Applications, or from Ports. If it isn't in Ports yet, update the gamelists (Main menu > Game
settings).

**Update:** the app looks for a new version each time it opens and offers it. Running the line above again also updates.
Your settings stay. A copy installed from BUA or SBUA is updated and removed there instead.

**Remove:**

```bash
bash /userdata/system/add-ons/8BitBato/uninstall.sh
```

> **What has been tried on real gear:** a Retro 87 (C64 edition) by USB cable: reading, changing and restoring keys, the
> small A and B keys, Super Buttons in jack A, and the Super Stick. An Ultimate 3-mode was recognised
> over Bluetooth, but its buttons weren't checked. Nothing else has been tried: the tests use pretend devices, the
> mouse and Pro 2 messages come from other open projects, and firmware updates follow Linux's `fwupd` (see
> [Credits](#credits-and-licence)). The controller profiles are checked against Batocera's own files.

![8BitBato on a real Batocera, with a Retro 87, Super Stick and Super Buttons](docs/real/photo.jpg)

## What it does

![The keyboard tab](docs/keyboard.png)

| Device | Button fixes in Batocera | Settings stored on it | Firmware updates |
|---|---|---|---|
| Retro Mechanical Keyboard, 87 keys (C64, N, Fami, M, Xbox) | Not needed | Keys, macros, Super Buttons, knob, game lock | No |
| Retro R8 Mouse | Not needed | Polling rate, DPI step, two side buttons | No |
| Pro 2 | Yes | Buttons, sticks, triggers, vibration | No |
| SN30 Pro+ | Yes | No | Yes |
| M30 | Yes | It has none | Yes |
| SN30 Pro, SF30 Pro | Uses what Batocera has | No | Yes |
| Ultimate 3-mode (Xbox) | Yes | No | No |
| N64 Mod Kit | Yes | No | No |

*No* means nobody has published a method that is safe to use here. For some of those, 8BitDo has its own
[web tool](https://web.8bitdo.com), a beta that runs in Chrome.

You can use the app with a controller (bottom button chooses, right button goes back), a keyboard or a mouse.

## Keyboard and mouse

- **Connect the keyboard with its USB cable and set its left switch to OFF.** Settings can't be changed over
  Bluetooth or the 2.4 GHz receiver. The settings are stored on the keyboard, so afterwards they work wirelessly too.
- Choose a key, choose what it sends, then **Write to keyboard**.
- **Mappings only apply while the heart light on the keyboard is on.** Press the heart button to switch.

| | |
|---|---|
| Keys | Any key can send another key, one of Ctrl/Shift/Alt/Super plus a key, F13-F24, a media key, or a mouse click (no one has reported trying clicks yet) |
| Super Buttons | The small A and B keys (red on some editions), and pads on all four jacks (A, B, X, Y) |
| Macros | Recorded as you type, up to 200 steps, repeated up to 99 times |
| Volume knob, game lock | How far each knob click goes, and blocking Super, Alt+Tab and Alt+F4 |
| Profiles | As many as you like, in `/userdata/system/configs/8bitbato/profiles` |
| Backups | The keyboard's profile is saved before every change; the last 30 are kept |
| R8 mouse | By cable: polling rate, DPI step, and F13-F24 on the two right-side buttons. By receiver: polling rate |

### Super Stick

Put its double plug in jacks X and Y, then choose **Joystick** on the Keyboard tab and pick arrow keys or WASD. If two
directions come out the wrong way round, choose *Swap left and right* or *Swap up and down*.

| Direction | Key in the app |
|---|---|
| Up | Jack Y, B |
| Down | Jack X, A |
| Left | Jack Y, A |
| Right | Jack X, B |

### Good to know

Every write is read back and compared. The keyboard's and mouse's own firmware can't be updated here: there is no known
way to recover from a failed update.

![The mouse tab](docs/mouse.png)

## Controllers

![The controllers tab](docs/controllers.png)

When an 8BitDo controller connects and Batocera has no profile for it, or a wrong one, the app writes the right one.
**Turn the controller off and on once** to use it. A mapping you made yourself is kept unless you choose *Replace my own
mapping*. You can turn all of this off with *Fix by itself*.

| Controller | Suggested mode |
|---|---|
| Pro 2 | D-input (switch on the back at D). In X-input several models look like the same pad |
| SN30 Pro+, M30 | D-input (turn it on with Start + B) |
| Ultimate 3-mode (Xbox) | Any |
| N64 Mod Kit | Bluetooth |

- On Batocera 44, the older `xpad` driver can take 8BitDo's Xbox pads, which loses their light and stored profiles. The
  service moves them to the `xone` driver.
- If Bluetooth pairing fails, update Batocera first. If it still fails, try *Bluetooth pairing help*. It is off by default.
- For a bug report, run `8bitbato controllers report FILE`. It leaves out Bluetooth addresses.

### Settings stored on a Pro 2

![The Pro 2 screen](docs/pro2.png)

Connect it by USB cable with the switch on its back at D, then choose **Controllers > Buttons, sticks, vibration**. For
each of its three profiles you can change every button and the two back buttons, stick and trigger ranges, vibration,
and swap or flip sticks and triggers. Macros already on it are kept, but can't be edited here.

The app only writes when it recognises everything on the controller. It saves a backup first, reads the result back,
and puts the old settings back if they differ. Backups are in `/userdata/system/configs/8bitbato/controller-backups`.
Pro 2 Wired and the first Ultimate controller use the same settings and also show up.

### Firmware updates

For the **SN30 Pro+, M30, SN30 Pro and SF30 Pro**, under **Controllers > Firmware**. The app shows each step and
starts only after you confirm.

- It uses the files 8BitDo gave to Linux's firmware project, and checks each one before use.
- It goes on only if the controller in update mode has the same version and is on the same USB port as before.
- Charge the controller first and don't unplug it during the update. If an update is cut off, open the same screen and
  choose *Finish the update*: the part of the controller that takes updates is not overwritten.

## Send to the developer

**Settings > Send to the developer** reports a problem without a GitHub account, or says how
something you tested went. Pick one, say what happened, read the whole report,
then choose *Send*. It becomes a public issue on this repository. It holds the app's, Batocera's and Linux's versions, the
8BitDo devices connected, and the app's own logs. Bluetooth and internet addresses are blanked, and your key mappings,
macros and profile names are never in it. The limit is 5 reports a day.

### Commands

`8bitbato --help` lists them. For example:

    8bitbato map "jack a a" f13
    8bitbato joystick arrows
    8bitbato macro f5 copy ctrl+c delay:50 ctrl+v
    8bitbato lock super alt+tab
    8bitbato pad
    8bitbato firmware
    8bitbato controllers
    8bitbato ports off
    8bitbato --demo          (the window with pretend devices)

## Where things are

| | |
|---|---|
| The app | `/userdata/system/add-ons/8BitBato` |
| Settings, profiles and backups | `/userdata/system/configs/8bitbato` |
| Background service | `eightbitbato`. It links the app into F1 at each boot and fixes controllers, so nothing needs saving to the overlay |
| Ports entry | Turn it off with **Settings > Show in Ports**. F1 always keeps the app |

## Not included

Compared with 8BitDo's Windows apps: the *No* entries in the table, controller macros, custom DPI values, mouse macros, keyboard
and mouse firmware, and 8BitDo's other keyboards, speakers and adapters.

## Tests

    python3 -m unittest discover -s tests
    bash tests/test_install.sh
    python3 tests/check_controllers.py <batocera.linux checkout>

A new version needs the same number in `install.sh` and `eightbitbato/__init__.py`. Pushing that to `main` makes the
release. `store/` has what the BUA and SBUA lists need.

## Credits and licence

GPL-3.0-or-later. Built on:

- [timoteuszelle/retro-keys](https://github.com/timoteuszelle/retro-keys) (GPL-3.0-or-later): keyboard messages, key
  names and layout, checked by its author on a real keyboard
- [spaghetticodez/8bitdo-retro](https://github.com/spaghetticodez/8bitdo-retro) (MIT): the mouse, and measurements of both
- [goncalor/8bitdo-kbd-mapper](https://github.com/goncalor/8bitdo-kbd-mapper) and
  [Aryaman73/8db-retro-config](https://github.com/Aryaman73/8db-retro-config) (GPL-3.0): facts about media keys and Super Buttons
- [thefixinhixon/8bitdo-ultimate-linux](https://github.com/thefixinhixon/8bitdo-ultimate-linux) (MIT): the volume knob,
  game lock and mouse clicks
- [TheJayMann/8bitdo-spec](https://github.com/TheJayMann/8bitdo-spec) (public domain): the settings stored on a Pro 2
- [fwupd](https://github.com/fwupd/fwupd) (LGPL-2.1-or-later): how firmware updates work, and
  [the firmware files](https://github.com/fwupd/8bitdo-firmware), which the app downloads when you ask for an update

8BitDo is a trademark of its owner.
