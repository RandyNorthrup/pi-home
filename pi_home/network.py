"""Where the Raspberry Pi is in the network, how a phone gets there, and what time it is."""

from dataclasses import dataclass
import json
from pathlib import Path
import socket
import sys
import time

import numpy as np

PORT = 8080
HOTSPOT = Path("/etc/motion_studio/wifi.json")          # made by the setup scripts of Motion Studio and Motion Games
REDIRECT = Path("/etc/pi-home/network.nft")             # made by network.sh: addresses work without the port
SYNCED = Path("/run/systemd/timesync/synchronized")     # there once the system has the time from the internet
LOOK = 1.0              # seconds
_ahead = None           # seconds between the clock of a phone and the one of the system


@dataclass(frozen=True)
class Now:
    """The network at this moment."""
    ready: bool = False         # whether Pi Home looks after it. If not, it only tells what it finds
    cable: str = ""             # "" for no socket, "off" for no cable, "waiting", "direct" for one without a router, or "on"
    cable_address: str = ""
    wifi: str = ""              # the name of the Wi-Fi that the Raspberry Pi has joined
    wifi_address: str = ""
    signal: int = 0             # how well it is received, in percent
    level: int = 0              # the same in dBm, if anybody knows it. The nearer to zero, the better
    radios: int = 0
    hotspot: bool = False       # whether it is on
    guests: int = 0             # phones in it
    ssid: str = ""              # of the hotspot
    password: str = ""
    portal: str = "192.168.4.1"
    places: tuple = ()          # the Wi-Fis in the air (nm.Place)
    known: frozenset = frozenset()  # names, as people see them, of those that the Raspberry Pi joins by itself
    can_look: bool = True       # False: the only radio is busy with the hotspot
    busy: str = ""              # what happens right now
    note: str = ""              # how the last change went
    good: bool = True           # whether that is good news
    bluetooth: str = ""         # the address for paired devices without any Wi-Fi
    limit: str = ""             # a sentence, if the hotspot and the Wi-Fi do not go together here

    @property
    def lan(self):
        """The addresses in networks of others, without http://. That of the Wi-Fi comes first, because phones are there and not at a cable."""
        port = "" if REDIRECT.exists() else f":{PORT}"
        return [address + port for address in (self.wifi_address, self.cable_address) if address]


class Plain:
    """Without NetworkManager, or without its part of the installer: this only looks. A frame asks several times, so it does that once a second."""

    def __init__(self):
        self._now, self._looked = Now(), -LOOK

    @property
    def now(self):
        if time.monotonic() - self._looked >= LOOK:
            self._now, self._looked = self._look(), time.monotonic()
        return self._now

    @staticmethod
    def _look():
        try:
            wifi = json.loads(HOTSPOT.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            wifi = None
        if not isinstance(wifi, dict) or not wifi.get("ap_enabled") or not wifi.get("ssid"):
            wifi = {}
        portal = str(wifi.get("portal_url", ""))
        portal = portal.removeprefix("http://").rstrip("/") if portal.startswith("http://") else Now.portal
        own, on = _own_address(), bool(wifi) and is_here(portal.split(":")[0])     # the file stays also while the hotspot is off
        return Now(cable="on", cable_address="" if on and own == portal else own, hotspot=on, ssid=str(wifi.get("ssid", "")), password=str(wifi.get("password", "")), portal=portal)

    def close(self):
        pass


def _own_address():
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
        try:
            probe.connect(("192.0.2.1", 9))  # an address that nobody has. This only looks up the way and sends nothing
            return probe.getsockname()[0]
        except OSError:
            return ""


def address(now, own=""):
    """Of the page for phones, without http://. ``own``: the address that a phone has used. It can only use the page in the same network."""
    if own and own != now.portal and (match := next((way for way in now.lan if way.split(":")[0] == own), "")):
        return match
    return now.portal if now.hotspot else next(iter(now.lan), f"{socket.gethostname()}.local:{PORT}")


def is_here(own):
    """Whether this computer has that address at the moment."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
        try:
            probe.bind((own, 0))
            return True
        except OSError:
            return False


def _escape(text):
    for mark in ("\\", ";", ",", ":", '"'):
        text = text.replace(mark, "\\" + mark)
    return text


def codes(now):
    """What a phone has to scan: (heading, text of the code, line below it). And a line about them.

    The address depends on the network of the phone. So with a hotspot beside
    another network, there is a code for phones that are in that one already."""
    found, line = [], ""
    near = next(iter(now.lan), "") if now.wifi_address or now.cable == "on" else ""     # there are no phones at a cable to a computer
    where = now.wifi if now.wifi and now.wifi_address else "the same network"
    if now.hotspot:
        text = f"WIFI:T:WPA;S:{_escape(now.ssid)};P:{_escape(now.password)};;" if now.password else f"WIFI:T:nopass;S:{_escape(now.ssid)};;"
        if near:
            found.append((f"Phone in {where}", f"http://{near}", near))
            line = f"A phone in {where} only needs the first code. Any other one needs the two on the right."
        found += [(f"{'Any other:  ' if near else ''}1  Join the Wi-Fi", text, now.ssid), ("2  Open the page", f"http://{now.portal}", now.portal)]
    else:
        page = near or address(now)
        found.append(("Open the page", f"http://{page}", page))
        line = f"Your phone has to be in the same Wi-Fi: {now.wifi}" if now.wifi else "Your phone has to be in the same network as this Raspberry Pi."
    return tuple(found), line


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
