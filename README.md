# Pi Home

A home screen for the Raspberry Pi. The Pi starts straight into it, without a login and without a desktop. Pick an app with a game controller, a keyboard, a mouse or a phone, and hold one button to come back.

![The home screen](docs/screenshots/light.jpg)

| | |
|---|---|
| ![Dark](docs/screenshots/dark.jpg) | ![Choosing with a phone](docs/screenshots/phone.jpg) |

## What you need

- A Raspberry Pi with Raspberry Pi OS Lite. It is tested on a 3 Model B+ with version 13.
- A TV, a monitor or a projector.
- One of these: a game controller (Xbox, PlayStation and others that SDL knows), a keyboard, a mouse, the remote control of the TV, or a phone in the same network.

## Installation

```bash
sudo apt-get update && sudo apt-get install -y git
git clone https://github.com/RandyNorthrup/pi-home.git
sudo pi-home/scripts/install.sh
```

Add the addresses of apps to the last line to install them as well:

```bash
sudo pi-home/scripts/install.sh \
  https://github.com/RandyNorthrup/pi-motion-games.git \
  https://github.com/RandyNorthrup/pi-motion-studio.git
```

They go to `~/apps`. The installer also gets the packages that they ask for, starts Pi Home with every boot, and keeps text off the display while the Pi starts.

| Later | |
|---|---|
| Update everything | `sudo pi-home/scripts/install.sh --update` |
| Back to the text console with its login | `sudo pi-home/scripts/install.sh --remove` |
| See what happens | `journalctl -u pi-home -f` |

Only the login on the display goes. SSH asks for a password or key as before.

## Using it

| | Controller | Keyboard | Mouse | TV remote |
|---|---|---|---|---|
| Move | D-pad or left stick | Arrow keys | Point | Arrows |
| Choose | A / ✕ | Enter | Click | OK |
| Back | B / ○ | Esc | Right click | Back |
| **Home, from any app** | Hold the Xbox or PS button for a second | Hold the Windows key for a second | | Hold Back for a second |

The remote control of a TV works through the HDMI cable if the TV has CEC and it is switched on in the menu of the TV. Makers have their own names for it: Anynet+ (Samsung), Simplink (LG), Bravia Sync (Sony), EasyLink (Philips), Viera Link (Panasonic).

**With a phone:** choose the green button. It shows a code for the Wi-Fi, if the Pi has a hotspot, and one for the page. Tap an app there, and the phone follows to the page of the app.

**Settings:** a light and a dark theme, the time until the screen saver, and what happens when the power comes back: the home screen, or the app that was on. The second one suits a display that runs all day.

**Screen saver:** after three minutes without a touch the picture turns black, with a few dim covers and the time floating through it. Nothing stays in its place, which spares projectors, above all those with a laser, and displays that burn in. After another half hour the picture stays black. Any button brings the home screen back.

## Adding an app of your own

An app is a folder in your home folder, in `~/apps` or in `/opt`, with a file `pi-home.json`:

```json
{
  "name": "My App",
  "about": "One line about it",
  "cover": "cover.jpg",
  "command": ["python3", "-m", "my_app"],
  "environment": {"SDL_AUDIODRIVER": "alsa"},
  "packages": ["python3-pygame"],
  "handover": true
}
```

Only `name` and `command` are needed. The cover is a square picture, best 512 × 512. `packages` are packages of Raspberry Pi OS. The home screen finds a new app the next time that it appears.

Pi Home ends itself on the display before an app starts, so the app has the Pi for itself: all of the memory, the display (KMS/DRM, for example through SDL) and port 8080. The app gets the environment variable `PI_HOME=1` and should end on `SIGTERM`. After twelve seconds it is ended the hard way. To offer a way back of its own, it only has to end.

**No black display while an app loads.** With `"handover": true`, Pi Home shows the cover until the app says that it is ready to draw. Call this right before you open the display or the port:

```python
def take_display():
    number = os.environ.pop("PI_HOME_DISPLAY", "")
    if number.isdecimal():
        with contextlib.suppress(OSError), socket.socket(fileno=int(number)) as line:
            line.settimeout(5)
            line.send(b".")
            line.recv(1)
```

## Working on it

```bash
pip install -r requirements-dev.txt
PI_HOME_APPS="/path/to/your/apps/*" python -m pi_home
python -m pytest
ruff check .
```

It runs in a window on a workstation. The font is [M PLUS 1p](https://fonts.google.com/specimen/M+PLUS+1p), under the [SIL Open Font License](pi_home/assets/OFL.txt). The code is under the [MIT License](LICENSE).
