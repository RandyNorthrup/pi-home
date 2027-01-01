# Pi Home

A home screen for the Raspberry Pi. The Pi starts straight into it, without a login and without a desktop. Pick an app with a game controller, a keyboard, a mouse or a phone, and hold one button to come back.

![The home screen](docs/screenshots/light.jpg)

| | |
|---|---|
| ![Dark](docs/screenshots/dark.jpg) | ![Choosing with a phone](docs/screenshots/phone.jpg) |

## What you need

- A Raspberry Pi with Raspberry Pi OS Lite. It is tested on a 3 Model B+ with version 13.
- A TV, a monitor or a projector. Or none: a phone, a tablet or a computer can be the display and the controller, see [below](#on-a-phone-a-tablet-or-a-computer).
- A power supply with 5.1 V that is strong enough for your model. With a webcam, an audio interface or a hard disk, also a USB hub with its own power supply. See [Power](#power).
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

**A mouse:** the pointer appears when you move a real mouse, and goes three seconds after the last move. The touchpad of a controller does not count as a mouse, so no pointer comes up while you play.

**With a phone:** choose the green button. It shows codes for the camera of the phone, and they follow the network. Without a hotspot, there is one code, for the page. With a hotspot beside your Wi-Fi, the first code is for phones that are in your Wi-Fi already, and the two on the right are for all others: join the hotspot, then open the page. Tap an app there, and the phone follows to the page of the app.

**Settings:** a light and a dark theme, the time until the screen saver, what happens when the power comes back, the network, the apps, and the [storage](#storage). After a power cut comes the home screen, or the app that was on. The second one suits a display that runs all day. Should the system itself ever fail, the Raspberry Pi starts again by itself after ten seconds. Nobody has to pull the plug.

**The next start is prepared:** the first start of a large app takes long, because the card is slow. So Pi Home reads what an app needs while you look at its tile, and after the power came what the app needs that was on last. On a Raspberry Pi 3 B+, two large apps were there after 8 seconds instead of 19 and after 6 instead of 12. If you press at once, the first of them takes 16. It finds out by itself what that is, while the app is on for the first time. It does not read while another app is on, while something is installed or the power is too low, and 250 MB of memory always stay free.

**Screen saver:** after three minutes without a touch the picture turns black, and light wanders through it: northern lights, a ribbon of fine threads, drops of color that melt into each other. The scenes take turns. Nothing stays in its place, which spares projectors, above all those with a laser, and displays that burn in.

![The screen saver](docs/screenshots/saver.jpg)

After another half hour the picture stays black. Any button brings the home screen back.

## The icons at the top

Go up from the apps to reach them, or click them. Each one says what it knows and opens the menu for it.

![The icons at the top](docs/screenshots/icons.jpg)

- **Wi-Fi:** the arcs and their color show how well the Raspberry Pi receives your Wi-Fi. The label has the level in dBm, and a number closer to zero is better. The icon opens the list of Wi-Fis. With only a cable, it is a plug instead.

  | Arcs | Color | Signal | Level |
  |---|---|---|---|
  | 3 | Green | Strong | −62 dBm or better |
  | 2 | Yellow | Good | −63 to −72 dBm |
  | 1 | Orange | Weak | −73 to −82 dBm |
  | Only the dot | Red | Very weak | Below −82 dBm |

- **Hotspot:** two linked rings, only there while the hotspot is on. They are gray while it waits for phones. Once phones are connected, they are green, with the number of phones.
- **Bluetooth:** pale while nothing is connected. The label has the names of what is.
- **A bolt**, orange or red: the Raspberry Pi gets too little power. It leads to what helps. See [Power](#power).

## Controllers and Bluetooth

![Pairing a controller](docs/screenshots/bluetooth.jpg)

A controller at a USB cable works at once. To use one without a cable, pair it. This has to be done only once:

1. Choose the Bluetooth icon at the top.
2. Hold the button for pairing on the controller:
   - **Xbox:** the small round button at the top, until the X blinks fast.
   - **PlayStation:** Share or Create together with the PS button.
   - **Nintendo:** the small SYNC button at the top.
   - **Steam and 8BitDo:** the button for pairing, until the light blinks.
3. Choose the controller in the list. **Its light stays on when it is done.**

From then on it connects by itself when you switch it on. Keyboards and mice are paired in the same way. If a keyboard needs a code, the display shows it. In the same list you can disconnect a device or forget it.

**Headphones and speakers** are paired in the same way. Hold their button for Bluetooth until they blink or say so, and choose them in the list. The sound of all apps comes out there, see [Sound](#sound). To hear whether all is well, choose them once more and then *Play a test sound*: left, right, both, and some music.

**What is in the list:** first what you have paired, then controllers, headphones, speakers, keyboards, mice and phones, and whatever is close or has just been switched on. Everything else, such as the lamp or the computer of a neighbor, is behind *Other devices nearby*, with the number of them, so that nobody chooses it by accident. If something of yours only says *New*, that is fine: some headphones tell what they are once they are connected.

**While headphones are connected,** the Raspberry Pi does not go on searching, because the sound could stutter. To pair something else then, choose *Look for new devices*. That search ends after a minute.

**With a phone:** the page has a link *Bluetooth*, for when there is no controller yet. As with the network, it asks for the code that the TV shows. Choose *Look for new devices* there. The Raspberry Pi only searches while somebody looks at the list, because Bluetooth and the built-in Wi-Fi share an antenna.

![Pairing with a phone](docs/screenshots/bluetooth-phone.jpg)

**Why there is a script for Bluetooth:** newer Xbox controllers use Bluetooth LE, and with the settings that Raspberry Pi OS comes with, they pair but never get ready. Their light goes on blinking, and no button works. They wait for a key that the Raspberry Pi does not hand out, and they ask for a connection that is so slow that it ends before the Raspberry Pi knows what the controller can do. `scripts/bluetooth.sh` changes both. The installer runs it, so you only need it for repairs:

```bash
sudo pi-home/scripts/bluetooth.sh             # set it up again
sudo pi-home/scripts/bluetooth.sh --remove    # back to how it was
```

Controllers that were paired before this change have to be paired once more.

## Sound

All sound of all apps comes out of the TV or monitor at HDMI, whatever else is plugged in. To choose another output, open the speaker at the top of the home screen and then *Play through*: the round audio jack, something at USB, or *TV and audio jack together*, which plays through both at the same moment. *Play a test sound* tells whether it works: a tone at the left, one at the right, one on both sides, and some music.

**What you choose stays,** also after a restart, an update, or when the TV was off. While it is not plugged in, the TV fills in, and as soon as it is there again, the sound goes back to it. *Automatic (TV)* takes your choice back.

**A display that takes no sound** says so to the Raspberry Pi. Then the sound comes out of the audio jack, and Pi Home tells you once. The same happens with a display that says nothing at all about itself, because the Raspberry Pi cannot send any sound to it, and while no display is there, even if you have chosen the TV.

**With a phone:** the page has a link *Sound* with the same choices and the volume. It asks for the code that the TV shows.

**Headphones and speakers with Bluetooth** go before all of that. Switch them on, and all sound is there. Switch them off, and it goes on where it was before, a moment later. The first time, they start at 40 percent, because they are close to your ears. Their own buttons and the volume of Pi Home are the same thing.

- In games you hear everything a moment late, about a fifth of a second. That is how Bluetooth works, and no setting changes it. For a game that needs quick reactions, use the TV or headphones with a cable.
- Of several headphones, those that came last play.
- To hear something from the TV while they are on, choose the TV under *Play through*. That counts until you switch them on again.
- Their microphone is not used. With it, all music would sound like a telephone.

The volume can be changed there, with the volume keys of a keyboard, and **in any app** with a controller: hold the home button and press up or down. Together with any other button, or with the right stick, the home button belongs to the app and does not lead home. Steam moves the mouse of your PC in this way.

`scripts/sound.sh` sets up PipeWire for this. The installer runs it. Phones that play music to [Pi Motion Studio](https://github.com/RandyNorthrup/pi-motion-studio) go on doing so: that way belongs to BlueALSA, and this script tells BlueALSA to leave the headphones alone.

## Power

![Too little power, and what helps](docs/screenshots/power.jpg)

With too little power a Raspberry Pi slows down to less than half. Shows and games stutter, cameras and sound can drop out, and nothing tells why. So Pi Home watches the voltage and says it:

- At the top of the home screen there is a bolt with *Too little power*, and the pages for phones have a notice.
- After an app that was slow because of it, Pi Home says so once.
- *Settings → Power supply* shows what draws the power and what helps. *Test the power* keeps the processor and the webcams busy for 15 seconds and tells whether the voltage holds. After a test that went well, the bolt is gone.

Nothing appears in front of an app that is running.

1. **Begin with the cable and the power supply.** Use a supply that is made for your Raspberry Pi, and a short cable. A 3 B+ at the 20 W charger of a tablet came up without a complaint, but the voltage fell as soon as it had to work hard, even with nothing plugged in. It was the cable: with another one at the same charger, the voltage held. Many chargers for phones are too weak by themselves, though. So change one thing, try *Test the power*, and then change the next.
2. **Then give webcams, audio interfaces and disks a USB hub with its own power supply.** Each of them may draw 500 mA or more.

| Model | Power supply | For all USB devices together |
|---|---|---|
| 5 | 5.1 V, 5 A | 1.6 A, or 0.6 A with a supply of 3 A |
| 4 B | 5.1 V, 3 A | 1.2 A |
| 3 B and 3 B+ | 5.1 V, 2.5 A | 1.2 A |
| Zero 2 W | 5.1 V, 2 A | What the supply leaves over |

The numbers are from the [documentation of Raspberry Pi](https://www.raspberrypi.com/documentation/computers/raspberry-pi.html). All models since the B+ of 2014 notice a voltage that is too low, except those of the Zero range. There the notice never appears.

## On a phone, a tablet or a computer

Open the address of the Raspberry Pi in a browser, and you are in front of it: the picture, the sound, and the controls for whatever is on. It works in every app and every game. So a Raspberry Pi needs no display at all: give it power, take a phone or a tablet, and begin.

![A game on a phone](docs/screenshots/play.jpg)

1. **Get there.** With a display: choose the green button at the top and scan the code. Without one: `http://raspberrypi.local`, or the address of the Raspberry Pi in your network. Or join its hotspot and open `http://192.168.4.1`. The installer tells the name and the password of the hotspot at the end, so write them down.
2. **Prove that you may,** once for each phone. The page asks by itself, and tells what helps at the moment:
   - The display shows six letters and digits. So does every phone that is in already.
   - Or somebody holds the home button of a real controller at the Raspberry Pi and presses right as well, for two seconds. That works while an app has the display, too.
   - In the hotspot of the Raspberry Pi no code is needed.
3. **Play.** The buttons are those of the console or the app that is on, with their own names, and there are no others. Several fingers work at once, and a finger may slide from one button to the next. In the picture, a finger is a finger: tap an app to open it, or a link in the browser. Where a text is wanted, touch the field below the picture, and the keyboard of the phone comes up. If a letter gets lost on the way, the page says so, and Enter first asks before it sends off the rest.

**The buttons go by themselves** as soon as somebody has something better: a controller, a keyboard, a mouse, a touch screen or the remote control of the TV at the Raspberry Pi, or a controller, a keyboard or a mouse at the phone or the computer that shows the page. They come back when it is gone. A touch on the picture brings them back before that.

**On its side,** a phone or a tablet shows games as large as it can, with the buttons in the corners. *Home*, the sound and the rest go away as soon as you play, so nothing covers the points. Touch the small line at the top to see them. In menus nothing lies on the picture, because there is something to read everywhere.

**With a computer** the keys do what the line below the picture says, and the mouse is a mouse.

- **Sound** plays on the phone from the first touch, because browsers allow none before that. The speaker at the top is only for this phone, and the room does not hear a difference. The three points at the top right change how loud it is in the room, and where the sound comes out there.
- **Four phones** can be four controllers.
- **More screens:** every phone, tablet or computer that opens the page shows the same picture, a moment late. For OBS or VLC, the page has an address that needs no code.
- **To turn it off:** *Settings → Watch from elsewhere*. An eye in the corner of the display tells how many are watching.
- **When somebody new comes in,** the phones that are in say so for three minutes, and can put the new one out again.
- **The list of all apps,** the files, the Wi-Fi and more are behind the three points. While an app like Motion Studio is on, a page of its own is there as well.

**No display, no phone that is in, and no controller?** Switch the Raspberry Pi off and on again. Without a display it makes its hotspot for 15 minutes, also beside another network, unless *Settings → Network* says *Never*. A device in the hotspot needs no code. While this starts, a Wi-Fi that the Raspberry Pi has joined can be away for some seconds. That does not happen while somebody watches over that Wi-Fi: then the hotspot does not come.

The picture has 1280 × 720 points and up to 30 pictures a second. The Raspberry Pi packs it with its video chip, and only while somebody looks. An app like Motion Studio that needs all of the graphics chip gets a smaller video for its own page. `scripts/eye.sh` sets all of this up, and the installer runs it.

## The Pi Store

![The Pi Store](docs/screenshots/store.jpg)

The orange bag opens it. Pick an app to read about it, and choose **Get**. The page says before that how much is downloaded and how much room it takes. The rest happens by itself, with the packages that the app needs, and you can go on meanwhile. If there is not enough room, nothing begins: the page says how much is missing, and *Make room* leads to the storage. The list of apps is in a repository of its own, [pi-store](https://github.com/RandyNorthrup/pi-store).

- **Updates:** a number at the bag tells how many there are. Update an app on its page, or all of them in *Settings → Apps*. Pi Home itself is among them. Only what has changed is downloaded. Nothing is updated without you, so nothing changes on the evening of a show.
- **Uninstalling:** on the page of the app or in *Settings → Apps*. What an app remembers, such as its settings, stays for the next time. If you want that gone too, choose *Uninstall and delete what it remembers*. Packages of Raspberry Pi OS that only this app needed go as well, and the question names them.
- **With a phone:** the page has a link *Pi Store*. As with the network, it asks for the code that the TV shows.

A new version is put together beside the old one and changes places with it only when it is complete. So a lost connection or a power cut never leaves half an app behind. A copy that you have changed yourself, or that did not come from the store, is never replaced, and Pi Home tells you before you uninstall one.

The store asks GitHub for the list after a start and then every six hours, and never while an app is on. A list that is the same as before is not downloaded again. It sends nothing about you or your apps, but as with every website, GitHub sees the address of your connection. Another list is possible: `PI_HOME_STORE` in the environment of the service is its address.

If a new version of Pi Home needs a change in the system, it runs its installer again by itself. That needs a user who may use `sudo` without a password, as the first user of many Raspberry Pis does. Otherwise it asks you to run `sudo pi-home/scripts/install.sh` once.

## Storage

![What takes the room](docs/screenshots/storage.jpg)

*Settings → Storage* shows what takes the room on the card, the largest first: every app, every folder with your files, and the system. The first time it counts for a while. After that it only looks at what has changed.

- **An app** has three parts: the app itself, what it remembers, and its cache, which comes back by itself. *Clear the cache* only takes the last one. An app may have something that it needs hours to make again, such as the pictures of a large collection. That has a line of its own, a question tells what you lose before it goes, and *Clean up* never takes it.
- **A folder** shows its files, the largest first. Mark what should go, and choose *Delete*. It cannot be undone, so a question names what goes. With a controller, right leads from the files to the buttons below, and left leads back.
- **Clean up** says what it frees before it begins: packages that are installed already, leftovers of interrupted downloads, programs that no app needs any more, old logs, and caches. Your files, what apps remember, Wi-Fis and paired devices always stay.

**It also looks after the card by itself**, but never while an app is on. Downloaded packages go right after an installation, and leftovers once a day. The journal of the system keeps at most 50 MB, unless you have set another limit. When room gets short, everything goes that *Clean up* would take, caches last. Only if that is not enough, what an app needs hours to make again goes as well, and one line on the home screen says so. Your files never go by themselves. Short means that less than 5 percent of the card are free, but at least 2 GB and at most 5 GB: a card that is nearly full gets slow and wears out, and the new version of a large app needs room beside the old one. If cleaning up is not enough, the home screen says so in one line, and the line leads here.

**With a phone:** the page has a link *Storage*. As with the network, it asks for the code that the TV shows.

![The storage on a phone](docs/screenshots/storage-phone.jpg)

`scripts/storage.sh` sets up what only the system may delete, which are packages and logs. The installer runs it. Where it has not run yet, the page says so in one sentence, and everything else works.

## Your films, music, pictures and games

![The page for files](docs/screenshots/files.jpg)

Everything goes into the folder `Files` in the home folder, with *Movies*, *Music*, *Pictures* and the folders that your apps ask for. There are two ways to fill it.

**With a phone, or with any browser:** choose *Settings → Files* on the display and scan the code. It opens the page and lets you in. Pick a folder, touch **Choose files**, and take as many as you like. On a computer, open the address below the code, choose *Files*, and drop files and whole folders on the page.

- A film may be as large as you want. If the connection is lost, it goes on by itself where it stopped. If you close the page, choose the same file again within three days, and only the rest is sent.
- You can start an app meanwhile. The files go on arriving. Only keep the page open and the phone awake.
- Nothing is overwritten or deleted without a question.
- Touch a file to get it on your phone or computer, to rename it or to delete it. **Get it on this device** works like any download: a large film goes straight to the disk of the device, and you can stop it. **New folder** is below the list.
- The back button of a phone leads through the folders, as in any app.
- 1 GB always stays free, because a Raspberry Pi with a full SD card does not work well.
- The speed depends on the network. 1 GB takes about a minute with a cable, two to five minutes with Wi-Fi and well over an hour over Bluetooth. That one is good for songs, and not for films.

**As a network drive, for a computer:** turn on *Share files in the network* in *Settings → Files* or on the page. The first time, this gets Samba from Raspberry Pi OS and takes some minutes. The display then shows what to type, for example `\\raspberrypi\Files` in the File Explorer of Windows or `smb://raspberrypi.local/Files` in the Finder of a Mac (press Command and K), with a name and a password that Pi Home has made up. *Help and a new password* tells how it works on a phone. The switch is off until you turn it on, and nothing of it runs while it is off.

**On a USB disk:** if the system mounts one in a place where your user may write, such as `/media/disk`, the folder can move there: `mv ~/Files /media/disk/Files && ln -s /media/disk/Files ~/Files`.

Uninstalling an app or Pi Home never touches these folders.

## The network

The Raspberry Pi can be in your Wi-Fi and have a hotspot of its own at the same time, with nothing but its built-in radio. *Settings → Network* shows how things are, and changes them.

| | |
|---|---|
| ![The network](docs/screenshots/network.jpg) | ![The list of Wi-Fis](docs/screenshots/wifis.jpg) |

- **A cable** needs no settings. Plug it in. A phone or a tablet with USB tethering counts as a cable, but any other way into the internet is preferred to its mobile data.
- **A Wi-Fi:** choose it from the list and type the password, with a keyboard or with the keys on the display. With a controller, X deletes, Y changes to capitals and Start joins. If the password is wrong, the display says so, and everything is as it was before.
- **The hotspot** is for phones that are not in your network, and for places without any. *Automatically* means that it comes on when there has been no other network for half a minute, and that it goes when there is one and no phone is in the hotspot any more. Without a display it also comes for the first 15 minutes after the power came, so that a phone always finds a way in. It can also be on *always* or *never*. Phones in the hotspot reach the Raspberry Pi, but not each other and not your network.

**With a phone:** the page has a link *Wi-Fi and hotspot*. It asks for a code that the TV shows, so only people in the room can change the network.

**Hotspot and Wi-Fi together:** the radio that is built into a Raspberry Pi 3 Model B+ does both at once, so it needs no adapter. Both share a channel then. With a second Wi-Fi adapter at the USB, the built-in one makes the hotspot and the other one joins your Wi-Fi. If you pull the adapter out, the built-in one does both again within about 20 seconds. If the router moves to another channel, the hotspot goes there as well: it is off for some 15 seconds, and phones come back by themselves. Where the chip or the channel does not allow that, the Raspberry Pi does one at a time and says so. Channels 52 to 144 belong to that case, because a hotspot would have to listen for radar first.

**Over Bluetooth, without any Wi-Fi:** a phone or a tablet that is paired with the Raspberry Pi can join a small network over Bluetooth. The page is then at `http://192.168.5.1`, and apps such as TouchOSC reach the Raspberry Pi at the same address. To pair it, choose the Bluetooth icon at the top and then *Connect a phone*. Then open Bluetooth in the settings of the phone, and choose the name that the display shows. This network leads to the Raspberry Pi and nowhere else, so the phone keeps its own way into the internet. It needs a phone that can use the internet of another device over Bluetooth.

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
  "cache": [".cache/my_app"],
  "folders": [{"path": "Games/NES", "title": "Nintendo (NES)", "types": [".nes", ".zip"], "about": "Games for the NES"}],
  "handover": true
}
```

Only `name` and `command` are needed. The cover is a square picture, best 512 × 512. `packages` are packages of Raspberry Pi OS. `data` names the files and folders in the home folder where the app remembers something. They have to be its own, so every word of the name of the app has to be in their names, as in this example. People can delete them when they uninstall it. `cache` names, by the same rule, what the app makes or downloads again by itself. Pi Home may empty it at any time while the app is not on, so nothing that somebody would miss may be in there. A cache may lie inside of `data`, but never the other way around. If your app needs hours to make one of them again, name it as `{"path": ".cache/my_app/pictures", "title": "Pictures of films", "loss": "Films show their title until the app has made the pictures again, which takes a night."}` instead: then it only goes after a question with this text, or as the very last thing when the card is full.

If your app has work that takes hours, such as making those pictures, name its command as `idle`, in the same way as `command`: `"idle": ["python3", "pictures.py"]`. Pi Home runs it with the lowest priority when nobody has pressed anything for ten minutes, as long as the Raspberry Pi is cool and has enough power, memory and room on its card. A press or a chosen app ends it at once and without a warning, so it has to go on by itself the next time. When it has ended by itself, it runs again after a day. If the power supply is too weak for it, it waits for an hour, then for two, four, eight, and at last for a day.

It works in a view of the system without sound, display, cameras and controllers, so nobody can hear or see it. What it writes to its folder for temporary files (`TMPDIR`) lies in the memory and is deleted afterwards. If it writes a line such as `made 34 covers` to its standard output, *Settings → Work while nobody is here* says "Last night, My App made 34 covers." The last line counts. People can turn all of this off there. A program that needs the Raspberry Pi for itself, such as for a measurement, can hold a lock on `~/.cache/pi-home/work.lock` (`flock`). Then no app works.

The home screen finds a new app the next time that it appears.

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

Such an app is started as soon as somebody chooses it, while its tile still grows. So load everything first and ask for the display last. An app without `handover` starts when the tile has grown, because it takes the display at once.

**The buttons on a phone.** While your app is on, a phone shows the picture of the display with controls below it. Tell in `pi-home.json` which ones, otherwise there is a whole controller:

```json
{
  "page": false,
  "colors": {"ground": "#140d21", "accent": "#ff68ba"},
  "controls": {"way": "cross", "buttons": {"a": "Jump", "b": "Back", "start": "Menu"}}
}
```

- `controls`: only what your app uses, with a word of up to 14 letters for each. The names are those of an Xbox controller: `a`, `b`, `x`, `y`, `lb`, `rb`, `lt`, `rt`, `select`, `start`, `ls`, `rs`, and two with a `+` between them for both at once. `way` is `cross`, `stick`, `both`, or empty for an app that wants a finger or a mouse. `look` adds the right stick. `rows` puts the buttons in rows instead of a diamond: `[["x", "y"], ["a", "b"]]`. `menu` keeps the picture free, for pages with something to read.
- `film`: people only look at it. The buttons on the picture go after five seconds, and a tap brings them back.
- `colors`: the page is dark and takes these two. `ground` lies around the picture, and `accent` is for what is pressed.
- `page`: `false` says that your app has no page of its own at port 8080. The address of the Raspberry Pi then leads to the picture.
- `tells`: `true` promises that your app writes its `controls` as soon as it hears a press, in the way that comes next. Until then the buttons on the phone stay pale. Without it, they are ready 2.5 seconds after your app has got the display.

If this changes while your app runs, write the new `controls` as JSON into the file that `PI_HOME_CONTROLS` names. Write another file beside it first and rename that, so that nobody reads half of it. `"typing": true` in there brings up the keyboard of the phone. Add `"secret": true` while the text is a password: the phone then hides what somebody types, and its keyboard does not learn it. Say only yes or no there, never anything about the text, because every device in the network can read these buttons. And `"page": true` tells that your app needs port 8080 from now on. If your app has a page of its own, put a link to the picture on it: `PI_HOME_WATCH_PAGE` is what comes behind the address of the Raspberry Pi, such as `:8082/`. It is missing while somebody has turned that off.

**Where phones find the app.** `PI_HOME_NETWORK` is the path of a JSON file that Pi Home keeps up to date while the app runs. Only the user of Pi Home can read it, because the password of the hotspot is in it. Read it again whenever you show how to connect, since the hotspot comes and goes:

```json
{
  "ssid": "Pi Home", "password": "...", "portal_url": "http://192.168.4.1", "ap_enabled": true,
  "addresses": ["http://192.168.1.20"], "wifi": "Name of the Wi-Fi", "bluetooth": "http://192.168.5.1"
}
```

`ap_enabled` tells whether the hotspot is on. `addresses` are those in other networks, the best one first, and `wifi` is empty without one. `bluetooth` is the address for paired devices, or empty. Port 80 leads to port 8080. The variable is missing where Pi Home does not look after the network.

**Files of people.** `PI_HOME_FILES` is the folder that people fill with a phone or a computer. `folders` in `pi-home.json` names the ones that your app reads. Pi Home makes them, shows them on its page, and only takes files there whose names end like one of the `types`. A `path` has up to three parts with plain letters, digits and spaces, `title` has up to 40 letters and `about` up to 80. Without `types`, everything is welcome. `Movies`, `Music` and `Pictures` are always there. If two apps name the same folder, it takes what both of them want. An `about` of yours for `Movies`, `Music` or `Pictures` takes the place of the text of Pi Home, so tell there what your app can play. Names that begin with a dot are files that are still arriving, so skip those. The folder may change at any time.

`PI_HOME_FILES_PAGE` is what comes behind an address of the Raspberry Pi to get to that page, such as `:8081/#...`. It works while your app is on, when port 8080 is yours. If there is nothing to play yet, show a code for `http://192.168.1.20` + `PI_HOME_FILES_PAGE`, with an address from `PI_HOME_NETWORK`. Whoever scans it is let in, so do not write it into a log.

## Working on it

```bash
pip install -r requirements-dev.txt
PI_HOME_APPS="/path/to/your/apps/*" python -m pi_home
python -m pytest
ruff check .
python scripts/bench_home.py
```

`python scripts/bench_upload.py` measures how quickly the page for files takes a large file, and how much of the processor that needs. `python scripts/bench_storage.py` counts 20,000 files, and measures whether the picture notices anything of it.

It runs in a window on a workstation. `bench_home.py` measures what Pi Home costs: the time for each frame, the time that its threads take, and how often it starts other programs. A Raspberry Pi 3 has 16.7 ms for a frame and is far slower than a PC, so run it before and after a change to the screen. The font is [M PLUS 1p](https://fonts.google.com/specimen/M+PLUS+1p), under the [SIL Open Font License](pi_home/assets/OFL.txt). [TweetNaCl.js](https://tweetnacl.js.org) is in the public domain. The code is under the [MIT License](LICENSE).
