"""Where the Raspberry Pi is in the network, and what time it is."""

import json
from pathlib import Path
import socket
import sys
import time

import numpy as np

PORT = 8080
HOTSPOT = Path("/etc/motion_studio/wifi.json")          # made by the setup scripts of Motion Studio and Motion Games
SYNCED = Path("/run/systemd/timesync/synchronized")     # there once the system has the time from the internet
_ahead = None           # seconds between the clock of a phone and the one of the system


def hotspot():
    """The Wi-Fi of the Raspberry Pi as a dictionary, or None."""
    try:
        wifi = json.loads(HOTSPOT.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return wifi if isinstance(wifi, dict) and wifi.get("ap_enabled") and wifi.get("ssid") else None


def address():
    """Of the page for phones, without http://."""
    wifi = hotspot()
    if wifi and str(wifi.get("portal_url", "")).startswith("http://"):
        return wifi["portal_url"].removeprefix("http://")
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
        try:
            probe.connect(("192.0.2.1", 9))  # an address that nobody has. This only looks up the way and sends nothing
            return f"{probe.getsockname()[0]}:{PORT}"
        except OSError:
            return f"{socket.gethostname()}.local:{PORT}"


def _escape(text):
    for mark in ("\\", ";", ",", ":", '"'):
        text = text.replace(mark, "\\" + mark)
    return text


def codes():
    """What a phone has to scan, in this order: (heading, text of the code, line below it)."""
    wifi, page = hotspot(), address()
    found = []
    if wifi:
        password = str(wifi.get("password", ""))
        text = f"WIFI:T:WPA;S:{_escape(wifi['ssid'])};P:{_escape(password)};;" if password else f"WIFI:T:nopass;S:{_escape(wifi['ssid'])};;"
        found.append(("1  Join the Wi-Fi", text, wifi["ssid"]))
    found.append((f"{len(found) + 1}  Open the page" if found else "Open the page", f"http://{page}", page))
    return tuple(found)


def qr(text):
    """The code as rows of True for black, or None without the package qrcode."""
    try:
        import qrcode
    except ImportError:
        return None
    code = qrcode.QRCode(error_correction=qrcode.constants.ERROR_CORRECT_M, box_size=1, border=1)
    code.add_data(text)
    code.make(fit=True)
    return np.array(code.get_matrix(), dtype=bool)


def set_clock(milliseconds):
    """A phone knows what time it is, and in which time zone. ``milliseconds`` since 1970, as if its local time were UTC."""
    global _ahead
    _ahead = milliseconds / 1000 - time.monotonic()


def clock():
    """(hour, minute), or None: a Raspberry Pi has no clock of its own, and a wrong time is worse than none."""
    if _ahead is not None:
        now = time.gmtime(_ahead + time.monotonic())
    elif sys.platform != "linux" or SYNCED.exists():
        now = time.localtime()
    else:
        return None
    return now.tm_hour, now.tm_min
