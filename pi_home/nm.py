"""Talks to NetworkManager, which looks after every connection of Raspberry Pi OS, through its program ``nmcli``.

``scripts/network.sh`` has allowed the user of Pi Home to change connections, so
nothing here runs as root, except for the second interface on a radio (``twin``).
"""

from dataclasses import dataclass
import hashlib
import logging
import os
from pathlib import Path
import subprocess
import time

log = logging.getLogger(__name__)

HOTSPOT = "pi-hotspot"                  # the connection that network.sh has made
NMCLI, IW, SUDO = "nmcli", "/usr/sbin/iw", "/usr/bin/sudo"
SYSTEM = Path("/sys/class/net")
LEVELS = Path("/proc/net/wireless")
TWIN = "ap0"
BLUETOOTH_RADIOS = Path("/sys/class/bluetooth")
OVER_BLUETOOTH, BRIDGE, BLUETOOTH = "pi-bluetooth", "btnet", "192.168.5.1"      # where devices that come over Bluetooth meet, and the address there. network.sh has made it
PATIENCE = 40                           # seconds that a connection may take
AWAY, SEARCHING, ADDRESSED, CONNECTED = 20, 30, 70, 100  # states of NetworkManager: unavailable, disconnected, getting an address, connected. Above, it is ending
RADAR = range(52, 145)                  # channels on which a hotspot has to listen for radar first, for a minute or more
REASONS = (                             # what nmcli says, and what it means
    ("Secrets were required", "password"), ("could not be found", "gone"), ("IP configuration could not be reserved", "address"),
    ("Timeout expired", "slow"), ("Not authorized", "rights"), ("nsufficient privileges", "rights"),
)


class Trouble(Exception):
    """``why`` is one of the words in REASONS, or "other"."""

    def __init__(self, text):
        super().__init__(next((line for line in text.splitlines() if line.startswith("Error")), text))  # nmcli adds warnings and hints
        self.why = next((why for part, why in REASONS if part in text), "other")


@dataclass(frozen=True)
class Device:
    """A network card, as it is now."""
    name: str
    kind: str                   # "wifi" or "ethernet"
    state: int = AWAY
    uuid: str = ""              # of the connection that it has
    address: str = ""           # with the length of the network behind it, such as 192.168.1.20/24
    gateway: str = ""           # there is one if the network has a router
    mac: str = ""
    plugged: bool = False       # a cable
    can_ap: bool = False        # whether this radio can be a hotspot
    usb: bool = False

    @property
    def on(self):
        """A cable may have a fixed address, which works at once although NetworkManager still waits for one of a router.
        And a Wi-Fi that has just gone is still connected for some seconds, but without an address."""
        return bool(self.address) and (ADDRESSED if self.kind == "ethernet" else CONNECTED) <= self.state <= CONNECTED

    @property
    def busy(self):
        return self.state > SEARCHING and not self.on


@dataclass(frozen=True)
class Saved:
    """A Wi-Fi that the Raspberry Pi knows."""
    uuid: str
    name: str                   # as people see it. NetworkManager does not tell the bytes
    hidden: bool = False


@dataclass(frozen=True)
class Place:
    """A Wi-Fi in the air. ``lock``: "" for none, "password", or "other" for what Pi Home cannot do."""
    ssid: str
    signal: int
    lock: str
    channel: int = 0
    sae: bool = False           # WPA3 only


def ask(*words, text=None, wait=20):
    """What nmcli says. ``text`` is typed into it."""
    try:
        answer = subprocess.run([NMCLI, *words], input=text, capture_output=True, encoding="utf-8", errors="surrogateescape",
                                env={**os.environ, "LC_ALL": "C.UTF-8"}, timeout=wait, check=False)
    except subprocess.TimeoutExpired:
        raise Trouble("Timeout expired") from None
    except OSError as error:
        raise Trouble(str(error)) from None
    if answer.returncode:
        raise Trouble(answer.stderr.strip() or answer.stdout.strip())
    return answer.stdout


def split(line):
    """The fields of a line of ``nmcli -t``: a colon ends a field unless there is a backslash before it."""
    fields, now, marks = [], "", iter(line)
    for mark in marks:
        if mark == "\\":
            now += next(marks, "")
        elif mark == ":":
            fields.append(now)
            now = ""
        else:
            now += mark
    return [*fields, now]


def _blocks(text):
    """The answers to ``show``: a line for each field, and an empty one between two things. Nothing is escaped here."""
    for block in text.strip("\n").split("\n\n"):
        facts = {}
        for line in block.splitlines():
            name, _, value = line.partition(":")
            facts.setdefault(name.removesuffix("[1]"), value)
        yield facts


def devices():
    fields = "GENERAL.DEVICE,GENERAL.TYPE,GENERAL.HWADDR,GENERAL.STATE,GENERAL.CON-UUID,WIRED-PROPERTIES.CARRIER,WIFI-PROPERTIES.AP,IP4.ADDRESS,IP4.GATEWAY"
    found = []
    for facts in _blocks(ask("-t", "-f", fields, "device", "show")):
        name, kind, state = facts.get("GENERAL.DEVICE", ""), facts.get("GENERAL.TYPE", ""), facts.get("GENERAL.STATE", "").split(" ")[0]
        if kind in ("wifi", "ethernet") and state.isdecimal() and int(state) >= AWAY:  # below: somebody else looks after it
            found.append(Device(
                name, kind, int(state), facts.get("GENERAL.CON-UUID", ""), facts.get("IP4.ADDRESS", ""), facts.get("IP4.GATEWAY", ""),
                facts.get("GENERAL.HWADDR", ""), facts.get("WIRED-PROPERTIES.CARRIER") == "on", facts.get("WIFI-PROPERTIES.AP") == "yes", _is_usb(name)))
    return found


def _is_usb(name):
    try:
        return "/usb" in (SYSTEM / name / "device").resolve().as_posix()
    except OSError:
        return False


def saved():
    """Every Wi-Fi that the Raspberry Pi knows. The hotspot is none of them."""
    numbers = [uuid for uuid, kind in map(split, ask("-t", "-f", "UUID,TYPE", "connection", "show").splitlines()) if kind == "802-11-wireless"]
    if not numbers:
        return []
    shown = ask("-t", "-f", "connection.uuid,802-11-wireless.ssid,802-11-wireless.mode,802-11-wireless.hidden", "connection", "show", *numbers)
    return [Saved(facts["connection.uuid"], readable(facts["802-11-wireless.ssid"]), facts.get("802-11-wireless.hidden") == "yes")
            for facts in _blocks(shown) if facts.get("802-11-wireless.mode") in ("infrastructure", "")]


def hotspot():
    """{"uuid", "ssid", "password"} of the hotspot, or None if network.sh has not made it."""
    try:
        shown = ask("-t", "-s", "-f", "connection.uuid,802-11-wireless.ssid,802-11-wireless-security.psk", "connection", "show", HOTSPOT)
    except Trouble:
        return None
    facts = next(_blocks(shown))
    return {"uuid": facts["connection.uuid"], "ssid": facts["802-11-wireless.ssid"], "password": facts.get("802-11-wireless-security.psk", "")}


def _lock(security):
    if security in ("", "--") or security == "OWE":
        return ""
    return "password" if "WPA" in security and "802.1X" not in security else "other"


def look(radio, *, fresh=True):
    """The Wi-Fis that a radio receives, the strongest first. Several senders of the same name count once."""
    words = "-t", "-f", "SSID-HEX,SIGNAL,SECURITY,CHAN,SSID", "device", "wifi", "list", "ifname", radio, "--rescan"
    for tries in range(4 if fresh else 1):
        try:
            shown = ask(*words, "yes" if fresh else "no", wait=30)
            break
        except Trouble:
            if tries == 3 or not fresh:
                return []
            time.sleep(1)       # right after the end of a hotspot the radio is not ready yet
    best = {}
    for line in shown.splitlines():
        fields = split(line)
        if len(fields) != 5 or not fields[0]:  # it hides its name
            continue
        raw, signal, security, channel, _ = fields
        try:
            ssid = bytes.fromhex(raw).decode("utf-8", "surrogateescape")
        except ValueError:
            continue
        signal = int(signal) if signal.isdecimal() else 0
        if ssid.strip("\0") and (ssid not in best or signal > best[ssid].signal):
            best[ssid] = Place(ssid, signal, _lock(security), int(channel) if channel.isdecimal() else 0, "WPA3" in security and "WPA1" not in security and "WPA2" not in security)
    return sorted(best.values(), key=lambda place: -place.signal)


def readable(ssid):
    """A name may be any bytes. This is what people see, and what NetworkManager tells about a saved Wi-Fi: Latin-1 if it is no UTF-8."""
    raw = ssid.encode("utf-8", "surrogateescape")
    try:
        text = raw.decode()
    except UnicodeDecodeError:
        text = raw.decode("latin-1")
    return "".join(mark if mark.isprintable() else "\N{REPLACEMENT CHARACTER}" for mark in text)


# -- changing something -------------------------------------------------------------------
def add(ssid, password="", *, sae=False, hidden=False):
    """Save a Wi-Fi that nobody has tried yet, and return its number. ``prove`` makes it one that comes back by itself."""
    words = ["connection", "add", "type", "wifi", "con-name", readable(ssid), "ifname", "*", "ssid", ssid, "connection.autoconnect", "no", "802-11-wireless.hidden", "yes" if hidden else "no"]
    if password:
        words += ["wifi-sec.key-mgmt", "sae" if sae else "wpa-psk"]
    said = ask(*words)
    uuid = said[said.rindex("(") + 1:said.rindex(")")]
    if password:
        try:
            _set_password(uuid, ssid, password, sae)
        except Trouble:
            forget(uuid)
            raise
    return uuid


def _set_password(uuid, ssid, password, sae):
    """Through the editor of nmcli, because everybody on the Raspberry Pi can read the words of a command."""
    if password != password.strip() and not sae:  # the editor cuts these spaces off. The key itself has none
        password = hashlib.pbkdf2_hmac("sha1", password.encode(), ssid.encode("utf-8", "surrogateescape"), 4096, 32).hex()
    said = ask("connection", "edit", "uuid", uuid, text=f"set 802-11-wireless-security.psk {password}\nsave persistent\nquit\n")
    if "successfully updated" not in said:
        raise Trouble("Secrets were required: the password cannot be saved")


def prove(uuid):
    """The Wi-Fi has worked. From now on the Raspberry Pi joins it by itself."""
    ask("connection", "modify", "uuid", uuid, "connection.autoconnect", "yes")


def join(uuid, radio):
    ask("-w", str(PATIENCE), "connection", "up", "uuid", uuid, "ifname", radio, wait=PATIENCE + 10)


def forget(uuid):
    ask("connection", "delete", "uuid", uuid)


def channel_of(radio):
    """The channel that a radio uses now, or 0."""
    for line in ask("-t", "-f", "IN-USE,CHAN", "device", "wifi", "list", "ifname", radio, "--rescan", "no").splitlines():
        used, channel = split(line)
        if used == "*" and channel.isdecimal():
            return int(channel)
    return 0


def channel_now(radio):
    """The channel that the kernel tells, or 0. It is right even while the radio is only trying to join."""
    try:
        answer = subprocess.run([IW, "dev", radio, "info"], capture_output=True, text=True, timeout=5, check=False)
    except (OSError, subprocess.TimeoutExpired):
        return 0
    return next((int(line.split()[1]) for line in answer.stdout.splitlines() if line.strip().startswith("channel ")), 0)


def level_of(radio):
    """How well a radio receives its Wi-Fi, in dBm, or 0 if nobody knows. The kernel tells that for free."""
    try:
        lines = LEVELS.read_text(encoding="ascii").splitlines()
    except (OSError, UnicodeDecodeError):
        return 0
    for line in lines:
        name, _, numbers = line.partition(":")
        fields = numbers.split()
        if name.strip() == radio and len(fields) > 2:
            try:
                return min(0, round(float(fields[2])))
            except ValueError:
                break
    return 0


def is_linked(radio):
    """Whether the kernel has a link there. NetworkManager still hopes for some seconds after it has gone."""
    try:
        return (SYSTEM / radio / "operstate").read_text(encoding="ascii").strip() == "up"
    except OSError:
        return False


def open_hotspot(radio, *, channel=6, mac=""):
    """Start it. ``mac``: an address of its own, for a second interface."""
    ask("connection", "modify", "--temporary", HOTSPOT, "802-11-wireless.band", "bg" if channel <= 14 else "a", "802-11-wireless.channel", str(channel), "802-11-wireless.cloned-mac-address", mac)
    ask("-w", "25", "connection", "up", HOTSPOT, "ifname", radio, wait=35)


def close_hotspot():
    ask("-w", "10", "connection", "down", HOTSPOT)


def wake():
    """Wi-Fi may have been switched off with ``nmcli`` or ``rfkill``. Returns whether it was."""
    off = ask("-t", "-f", "WIFI", "radio").strip() == "disabled"
    if off:
        ask("radio", "wifi", "on")
    return off


# -- a second interface -------------------------------------------------------------------------
def _iw(*words):
    try:
        answer = subprocess.run([SUDO, "-n", IW, "dev", *words], capture_output=True, text=True, timeout=10, check=False)
    except (OSError, subprocess.TimeoutExpired) as error:
        raise Trouble(str(error)) from None
    if answer.returncode:
        raise Trouble(answer.stderr.strip())


def add_twin(radio):
    _iw(radio, "interface", "add", TWIN, "type", "__ap")


def remove_twin():
    if (SYSTEM / TWIN).exists():
        _iw(TWIN, "del")


def twin_address(mac):
    """An address for the second interface, made from that of the first one."""
    first, *rest = (int(part, 16) for part in mac.split(":"))
    return ":".join(f"{part:02X}" for part in ((first | 2) ^ 4, *rest))


def bluetooth():
    """The address for devices that are connected over Bluetooth, or "" without that way."""
    return BLUETOOTH if (SYSTEM / BRIDGE).exists() else ""


def misses_bluetooth():
    """Whether there is a radio for the network over Bluetooth, but not the network."""
    return any(BLUETOOTH_RADIOS.glob("hci*")) and not (SYSTEM / BRIDGE).exists()


def switch_bluetooth(on, *, wait=10):
    """The network for paired devices. It has to be off while the radio starts again, or else NetworkManager fails with it and gives up for minutes."""
    try:
        ask("-w", str(wait), "connection", "up" if on else "down", OVER_BLUETOOTH, wait=15)
    except Trouble as error:
        log.debug("the network over Bluetooth: %s", error)


def guests(radio):
    """How many phones have joined the hotspot."""
    try:
        answer = subprocess.run([IW, "dev", radio, "station", "dump"], capture_output=True, text=True, timeout=5, check=False)
    except (OSError, subprocess.TimeoutExpired):
        return 0
    return sum(line.startswith("Station ") for line in answer.stdout.splitlines())
