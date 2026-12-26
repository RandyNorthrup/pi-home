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

The installer starts Pi Home with every boot and keeps text off the display while the Pi starts. The Pi Store is a part of it: open the orange bag on the display to get apps.

To install apps right away, add their names to the last line. An address of a Git repository works as well:

```bash
sudo pi-home/scripts/install.sh pi-motion-studio pi-camera-wall
```

| Later | |
|---|---|
| Update everything | *Settings → Apps → Update everything*, or `sudo pi-home/scripts/install.sh --update` |
| Back to the text console with its login | `sudo pi-home/scripts/install.sh --remove` |
| See what happens | `journalctl -u pi-home -f` |

Only the login on the display goes. SSH asks for a password or key as before.

## Using it

| | Controller | Keyboard | Mouse | TV remote |
|---|---|---|---|---|
| Move | D-pad or left stick | Arrow keys | Point | Arrows |
| Choose | A / ✕ | Enter | Click | OK |
| Back | B / ○ | Esc | Right click | Back |
| **Home, from any app** | Hold the Xbox, PS or Steam button for a second | Hold the Windows key for a second | | Hold Back for a second |

The remote control of a TV works through the HDMI cable if the TV has CEC and it is switched on in the menu of the TV. Makers have their own names for it: Anynet+ (Samsung), Simplink (LG), Bravia Sync (Sony), EasyLink (Philips), Viera Link (Panasonic).

**With a phone:** choose the green button. It shows a code for the Wi-Fi, if the Pi has a hotspot, and one for the page. Tap an app there, and the phone follows to the page of the app.

**Settings:** a light and a dark theme, the time until the screen saver, what happens when the power comes back, the network, and the apps. After a power cut comes the home screen, or the app that was on. The second one suits a display that runs all day.

**Screen saver:** after three minutes without a touch the picture turns black, and light wanders through it: northern lights, a ribbon of fine threads, drops of color that melt into each other. The scenes take turns. Nothing stays in its place, which spares projectors, above all those with a laser, and displays that burn in.

![The screen saver](docs/screenshots/saver.jpg)

 After another half hour the picture stays black. Any button brings the home screen back.

## The Pi Store

![The Pi Store](docs/screenshots/store.jpg)

The orange bag opens it. Pick an app to read about it, and choose **Get**. The rest happens by itself, with the packages that the app needs, and you can go on meanwhile. The list of apps is in a repository of its own, [pi-store](https://github.com/RandyNorthrup/pi-store).

- **Updates:** a number at the bag tells how many there are. Update an app on its page, or all of them in *Settings → Apps*. Pi Home itself is among them. Nothing is updated without you, so nothing changes on the evening of a show.
- **Uninstalling:** on the page of the app or in *Settings → Apps*. What an app remembers, such as its settings, stays for the next time. If you want that gone too, choose *Uninstall and delete its settings*.
- **With a phone:** the page has a link *Pi Store*. As with the network, it asks for the code that the TV shows.

A new version is put together beside the old one and changes places with it only when it is complete. So a lost connection or a power cut never leaves half an app behind. A copy that you have changed yourself, or that did not come from the store, is never replaced, and Pi Home tells you before you uninstall one.

The store asks GitHub for the list after a start and then every six hours, and never while an app is on. It sends nothing about you or your apps, but as with every website, GitHub sees the address of your connection. Another list is possible: `PI_HOME_STORE` in the environment of the service is its address.

If a new version of Pi Home needs a change in the system, it runs its installer again by itself. That needs a user who may use `sudo` without a password, as the first user of many Raspberry Pis does. Otherwise it asks you to run `sudo pi-home/scripts/install.sh` once.

## Your films, music, pictures and games

![The page for files](docs/screenshots/files.jpg)

Everything goes into the folder `Files` in the home folder, with *Movies*, *Music*, *Pictures* and the folders that your apps ask for. There are two ways to fill it.

**With a phone, or with any browser:** choose *Settings → Files* on the display and scan the code. It opens the page and lets you in. Pick a folder, touch **Choose files**, and take as many as you like. On a computer, open the address below the code, choose *Files*, and drop files and whole folders on the page.

- A film may be as large as you want. If the connection is lost, it goes on by itself where it stopped. If you close the page, choose the same file again within three days, and only the rest is sent.
- You can start an app meanwhile. The files go on arriving. Only keep the page open and the phone awake.
- Nothing is overwritten or deleted without a question.
- 1 GB always stays free, because a Raspberry Pi with a full SD card does not work well.
- The speed depends on the network. 1 GB takes about a minute with a cable, two to five minutes with Wi-Fi and well over an hour over Bluetooth. That one is good for songs, and not for films.

**As a network drive, for a computer:** turn on *Share files in the network* in *Settings → Files* or on the page. The first time, this gets Samba from Raspberry Pi OS and takes some minutes. The display then shows what to type, for example `\\raspberrypi\Files` in the File Explorer of Windows or `smb://raspberrypi.local/Files` in the Finder of a Mac (press Command and K), with a name and a password that Pi Home has made up. *Help and a new password* tells how it works on a phone. The switch is off until you turn it on, and nothing of it runs while it is off.

**On a USB disk:** if the system mounts one in a place where your user may write, such as `/media/disk`, the folder can move there: `mv ~/Files /media/disk/Files && ln -s /media/disk/Files ~/Files`.

Uninstalling an app or Pi Home never touches these folders.

## The network

The Raspberry Pi can be in your network and have a hotspot of its own at the same time. *Settings → Network* shows how things are, and changes them.

![The network](docs/screenshots/network.jpg)

- **A cable** needs no settings. Plug it in.
- **A Wi-Fi:** choose it from the list and type the password, with a keyboard or with the keys on the display. With a controller, X deletes, Y changes to capitals and Start joins. If the password is wrong, the display says so, and everything is as it was before.
- **The hotspot** is for phones that are not in your network, and for places without any. *Automatically* means that it comes on when there has been no other network for half a minute, and that it goes when there is one and no phone is in the hotspot any more. It can also be on *always* or *never*. Phones in the hotspot reach the Raspberry Pi, but not each other and not your network.

**With a phone:** the page has a link *Wi-Fi and hotspot*. It asks for a code that the TV shows, so only people in the room can change the network.

**Hotspot and Wi-Fi together:** the Wi-Fi that is built into a Raspberry Pi 3 Model B+ does both at once, so it needs no adapter. Both share a channel then. With a second Wi-Fi adapter at the USB, the built-in one makes the hotspot and the other one joins your Wi-Fi. If you pull the adapter out, the built-in one does both again within about 20 seconds. If the router moves to another channel, the hotspot goes there as well: it is off for some 15 seconds, and phones come back by themselves. Where the chip or the channel does not allow that, the Raspberry Pi does one at a time and says so. Channels 52 to 144 belong to that case, because a hotspot would have to listen for radar first.

**Over Bluetooth, without any Wi-Fi:** a phone or a tablet that is paired with the Raspberry Pi can join a small network over Bluetooth. The page is then at `http://192.168.5.1`, and apps such as TouchOSC reach the Raspberry Pi at the same address. Pair it in an app that allows that: in Motion Studio, that is **Connect a phone**. It leads to the Raspberry Pi and nowhere else, so the phone keeps its own way into the internet. It needs a phone that can use the internet of another device over Bluetooth.

**Channels** depend on the country: `sudo raspi-config nonint do_wifi_country US`

**A fixed address beside the one of the router**, for a direct cable to a computer. `nmcli connection show` tells the name of the connection:

```bash
sudo nmcli connection modify "Wired connection 1" ipv4.method auto ipv4.addresses 192.168.88.2/24 ipv4.dhcp-timeout infinity
sudo nmcli connection up "Wired connection 1"
```

The last word matters: without it, the fixed address goes away after some minutes when there is no router.

**If Motion Studio or Motion Games had a hotspot here before**, it keeps its name and its password. The installer hands it over from hostapd to NetworkManager, and `--remove` hands it back. To leave the network alone, install with `sudo KEEP_NETWORK=1 pi-home/scripts/install.sh`.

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
  "data": [".my_app.json", ".local/share/my_app"],
  "folders": [{"path": "Games/NES", "title": "Nintendo (NES)", "types": [".nes", ".zip"], "about": "Games for the NES"}],
  "handover": true
}
```

Only `name` and `command` are needed. The cover is a square picture, best 512 × 512. `packages` are packages of Raspberry Pi OS. `data` names the files and folders in the home folder where the app remembers something. They have to be its own, so every word of the name of the app has to be in their names, as in this example. People can delete them when they uninstall it. The home screen finds a new app the next time that it appears.

To put it into the store, see [pi-store](https://github.com/RandyNorthrup/pi-store#adding-an-app).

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

**Where phones find the app.** `PI_HOME_NETWORK` is the path of a JSON file that Pi Home keeps up to date while the app runs. Only the user of Pi Home can read it, because the password of the hotspot is in it. Read it again whenever you show how to connect, since the hotspot comes and goes:

```json
{
  "ssid": "Pi Home", "password": "...", "portal_url": "http://192.168.4.1", "ap_enabled": true,
  "addresses": ["http://192.168.1.20"], "wifi": "Name of the Wi-Fi", "bluetooth": "http://192.168.5.1"
}
```

`ap_enabled` tells whether the hotspot is on. `addresses` are those in other networks, the best one first, and `wifi` is empty without one. `bluetooth` is the address for paired devices, or empty. Port 80 leads to port 8080. The variable is missing where Pi Home does not look after the network.

**Files of people.** `PI_HOME_FILES` is the folder that people fill with a phone or a computer. `folders` in `pi-home.json` names the ones that your app reads. Pi Home makes them, shows them on its page, and only takes files there whose names end like one of the `types`. A `path` has up to three parts with plain letters, digits and spaces, `title` has up to 40 letters and `about` up to 80. Without `types`, everything is welcome. `Movies`, `Music` and `Pictures` are always there. If two apps name the same folder, it takes what both of them want. Names that begin with a dot are files that are still arriving, so skip those. The folder may change at any time.

`PI_HOME_FILES_PAGE` is what comes behind an address of the Raspberry Pi to get to that page, such as `:8081/#...`. It works while your app is on, when port 8080 is yours. If there is nothing to play yet, show a code for `http://192.168.1.20` + `PI_HOME_FILES_PAGE`, with an address from `PI_HOME_NETWORK`. Whoever scans it is let in, so do not write it into a log.

## Working on it

```bash
pip install -r requirements-dev.txt
PI_HOME_APPS="/path/to/your/apps/*" python -m pi_home
python -m pytest
ruff check .
```

`python scripts/bench_upload.py` measures how quickly the page for files takes a large file, and how much of the processor that needs.

It runs in a window on a workstation. The font is [M PLUS 1p](https://fonts.google.com/specimen/M+PLUS+1p), under the [SIL Open Font License](pi_home/assets/OFL.txt). [TweetNaCl.js](https://tweetnacl.js.org) is in the public domain. The code is under the [MIT License](LICENSE).
