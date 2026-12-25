# Security

Pi Home is made for a Raspberry Pi in a home, a studio or a workplace, and for the people in the same room and network.

- **At the Pi** nobody has to log in. Whoever holds the controller can start the installed apps and turn the Pi off, and nothing else. There is no shell and no file manager.
- **On the network** the page on port 8080 lists the apps and starts one of them. It cannot end an app, turn the Pi off, install anything or read a file, and it takes no text other than the name of an app, the time, and what is needed to join a Wi-Fi. Other websites cannot use it through the browser of a visitor, because a request needs a header that they cannot send. It has no password, so use it in a network that you trust, or behind the password of its Wi-Fi.
- **Changing the network with a phone** needs a code of six letters that only the display shows, for three minutes after somebody has asked for it. After five wrong tries there is a new one. Everything that the page then sends is sealed (X25519 and XSalsa20-Poly1305, with TweetNaCl in the browser and libsodium here), so the password of a Wi-Fi cannot be read by others in the network, although the page comes over plain HTTP. What this cannot stop is somebody in the same network who changes the page itself on its way to the phone. Inside the hotspot phones are kept apart, which makes that hard. If you do not trust the network that you are in, change the settings at the display.
- **The password of a Wi-Fi** goes to NetworkManager, which keeps it in a file for root only. It is in no log and on no command line. The password of the hotspot is meant for guests: the display shows it as a code.
- **The hotspot** lets phones reach the Raspberry Pi, but not each other, not your network and not the internet.
- **On the system** it runs as an ordinary user. The installer allows that user exactly these commands as root: `systemctl poweroff`, `systemctl reboot`, and `iw` to add and remove the one interface `ap0`. A rule for polkit lets the same user change the connections of NetworkManager, the cable included.
- **SSH** stays as it was.
- Every app runs with the rights of the same user. Install only those that you trust.

Please report a problem through the *Security* tab of this repository rather than in a public issue.
