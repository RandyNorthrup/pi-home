# Security

Pi Home is made for a Raspberry Pi in a home, a studio or a workplace, and for the people in the same room and network.

- **At the Pi** nobody has to log in. Whoever holds the controller can start the installed apps and turn the Pi off, and nothing else. There is no shell and no file manager.
- **On the network** the page on port 8080 lists the apps and starts one of them. It cannot end an app, turn the Pi off, install anything or read a file, and it takes no text other than the name of an app and the time. Other websites cannot use it through the browser of a visitor, because a request needs a header that they cannot send. It has no password, so use it in a network that you trust, or behind the password of its Wi-Fi.
- **On the system** it runs as an ordinary user. The installer allows that user exactly two commands as root: `systemctl poweroff` and `systemctl reboot`.
- **SSH** stays as it was.
- Every app runs with the rights of the same user. Install only those that you trust.

Please report a problem through the *Security* tab of this repository rather than in a public issue.
