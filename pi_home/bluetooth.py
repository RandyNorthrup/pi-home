"""Bluetooth: finds controllers, headphones, keyboards, mice and phones, and pairs them.

BlueZ, a part of Raspberry Pi OS, does the work. ``busctl`` asks it what there is
and tells it what to change. Its own program ``bluetoothctl`` runs beside that while
somebody looks for devices: it keeps the search going, and hears what BlueZ wants to
know while a device is being paired.

On a Raspberry Pi, Wi-Fi and Bluetooth share an antenna. So nothing is searched for
unless somebody looks at the list.

All changes happen in one thread. Others read ``now`` and call the first few methods.
"""

from collections import deque
from dataclasses import dataclass
import logging
from pathlib import Path
import re
import shutil
import subprocess
import threading
import time

from . import nm
from .pace import easy

log = logging.getLogger(__name__)

SERVICE, ADAPTER, DEVICE, BATTERY = "org.bluez", "org.bluez.Adapter1", "org.bluez.Device1", "org.bluez.Battery1"
BUSCTL, HELPER = "busctl", "bluetoothctl"
RADIOS, INPUTS = Path("/sys/class/bluetooth"), Path("/proc/bus/input/devices")
VISIBLE = 120.0         # seconds in which a phone can find the Raspberry Pi
STAYS = 3.0             # seconds that the search goes on after somebody has last looked at the list
EAGER, CALM = 1.0, 60.0 # seconds between two looks at the devices, while somebody reads the list and otherwise
SOON = 1.5              # seconds after which it looks once more when something has come or gone
PAIRING, JOINING = 45, 20   # seconds that these may take
LOOPS, WITHIN = 4, 12.0     # so many new connections in so many seconds: the device has another key than the Raspberry Pi
APPEARS = 15                # seconds that such a device gets to be found again
WAKES = 10.0                # seconds until a connected controller has told which buttons it has
HUSH = 10.0                 # seconds without a search after headphones have connected. The sound would have gaps from the beginning
KINDS = {"input-gaming": "pad", "input-keyboard": "keyboard", "input-mouse": "mouse", "input-tablet": "mouse", "phone": "phone", "computer": "computer"}
PLAYS = " All sound comes out there now."
ORDER = "pad", "keyboard", "mouse", "phone", "sound", "computer", ""
PAD = re.compile(r"controller|gamepad|joy-?con|joystick|dualsense|dualshock|xbox|8bitdo|stadia|\bpad\b", re.IGNORECASE)
NUMBER = re.compile(r"(?:[0-9A-F]{2}[:-]?){6}", re.IGNORECASE)      # some say their address instead of a name
COLORS = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]|[\x01\x02]")
ASKS = re.compile(r"Confirm passkey (\d+) \(yes/no\):")
ALLOWS = re.compile(r"(?:Accept pairing|Authorize service \S+) \(yes/no\):")
WANTS = re.compile(r"Enter (?:PIN code|passkey \([^)]*\)):")
TELLS = re.compile(r"(?:Passkey|PIN code): (\w+)\s*\n")
ENDS = re.compile(r"Request cancell?ed")
# Quotation marks inside of a name have a backslash before them, so no device can pretend to be another one with its name.
FACTS = re.compile(r'"(Address|Name|Alias|Icon)" s "((?:[^"\\]|\\.)*)"|"(Paired|Connected|Powered)" b (true|false)|"(Percentage)" y (\d+)', re.DOTALL)
PLACES = re.compile(r'"(/org/bluez[^"\\]*)" \d+ (?="org)|"(org\.bluez\.(?:Adapter1|Device1|Battery1))" \d+ (?=")')
ESCAPES = re.compile(rb"\\(?:x([0-9a-fA-F]{2})|([0-7]{3})|(.))", re.DOTALL)
LETTERS = {b"n": b"\n", b"t": b"\t", b"r": b"\r", b"a": b"\a", b"b": b"\b", b"f": b"\f", b"v": b"\v"}


@dataclass(frozen=True)
class Device:
    address: str
    name: str
    kind: str = ""              # one of ORDER
    paired: bool = False
    connected: bool = False
    battery: int | None = None  # percent


@dataclass(frozen=True)
class Now:
    there: bool = False         # whether there is a radio for Bluetooth
    name: str = ""              # as others see this Raspberry Pi
    devices: tuple = ()         # the known ones first, then what is in the air
    searching: bool = False
    visible: int = 0            # for how many more seconds a phone can find the Raspberry Pi
    busy: str = ""              # what happens right now
    note: str = ""              # how the last change went
    good: bool = True
    question: str = ""          # a code. Somebody has to say whether the other device shows the same one
    typing: str = ""            # a code that has to be typed on the keyboard that is being paired


def ask(*words):
    """What BlueZ answers, or None if there is no answer."""
    try:
        answer = subprocess.run([BUSCTL, "--timeout=4", *words], capture_output=True, encoding="utf-8", errors="replace", timeout=8, check=False)
    except (OSError, subprocess.SubprocessError) as error:
        log.debug("busctl %s: %r", words, error)
        return None
    if answer.returncode:
        log.debug("busctl %s: %s", words, answer.stderr.strip())
        return None
    return answer.stdout


def read(text):
    """What Pi Home needs of all that BlueZ knows, as {path: {interface: {property: value}}}.

    Beside some devices there are thirty others, and each of them tells a lot. To read
    all of it takes a Raspberry Pi so long that the picture stutters. busctl could
    write JSON as well, but not with what many devices tell about themselves.
    """
    found, its, rest = {}, {}, easy()
    parts = PLACES.split(text)
    for path, interface, facts in zip(parts[1::3], parts[2::3], parts[3::3], strict=True):
        if path:
            its = found[path] = {}
            continue
        its[interface] = {}
        for name, value, what, yes, number, count in FACTS.findall(facts):
            its[interface][name or what or number] = _plain(value) if name else yes == "true" if what else int(count)
        rest()
    return found


def _plain(text):
    """Without the marks that busctl puts before special letters."""
    if "\\" not in text:
        return text
    return ESCAPES.sub(lambda found: bytes([int(found[1], 16)]) if found[1] else bytes([int(found[2], 8)]) if found[2] else LETTERS.get(found[3], found[3]),
                       text.encode()).decode("utf-8", "replace")


def begin(path, what, seconds):
    """Ask for something that takes its time. BlueZ stops with it if this process ends early."""
    return subprocess.Popen([BUSCTL, f"--timeout={seconds}", "call", SERVICE, path, DEVICE, what], stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True)


def helper():
    return subprocess.Popen([HELPER, "--agent", "KeyboardDisplay"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                            encoding="utf-8", errors="replace", bufsize=1)


def objects():
    return read(ask("call", SERVICE, "/", "org.freedesktop.DBus.ObjectManager", "GetManagedObjects") or "")


def _built_in(path):
    """A radio that is a part of the Raspberry Pi shares its antenna with the Wi-Fi, so any other one is better."""
    return "/usb" not in (RADIOS / path.rsplit("/", 1)[-1] / "device").resolve().as_posix()


def is_wired():
    """Whether a controller is at a cable. One that is there and on Bluetooth as well goes back and forth between the two."""
    try:
        blocks = INPUTS.read_text(encoding="utf-8", errors="replace").split("\n\n")
    except OSError:
        return False
    return any(re.search(r"Bus=0003\b", block) and re.search(r"Handlers=.*\bjs\d", block) for block in blocks)


def arrivals():
    """{address: number} of what is connected over Bluetooth. The number is another one after each new connection."""
    try:
        text = INPUTS.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return {}
    found = {}
    for block in text.split("\n\n"):
        address, number = re.search(r"^U: Uniq=((?:[0-9a-f]{2}:){5}[0-9a-f]{2})$", block, re.MULTILINE | re.IGNORECASE), re.search(r"/input(\d+)$", block, re.MULTILINE)
        if address and number and re.search(r"Bus=0005\b", block):
            found[address[1].upper()] = max(int(number[1]), found.get(address[1].upper(), 0))
    return found


def inputs():
    """The numbers of all that is connected over Bluetooth, also of what does not tell its address."""
    try:
        text = INPUTS.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return set()
    return {found[1] for block in text.split("\n\n") if re.search(r"Bus=0005\b", block) and (found := re.search(r"/input(\d+)$", block, re.MULTILINE))}


def connections():
    """The radios, and what is connected to them. Each connection is a folder of its own."""
    try:
        return tuple(sorted((place.name, place.stat().st_ino) for place in RADIOS.iterdir()))
    except OSError:
        return ()


def kind_of(facts):
    icon, name = facts.get("Icon", ""), facts.get("Name", "")
    return KINDS.get(icon) or ("sound" if icon.startswith("audio") else "pad" if PAD.search(name) else "")


class Plain:
    """Without Bluetooth."""
    now = Now()

    def watch(self):
        pass

    look = close = watch


class Bluetooth(threading.Thread):
    def __init__(self, *, clock=time.monotonic):
        super().__init__(daemon=True, name="bluetooth")
        self._clock, self._orders, self._wake, self._over = clock, deque(), threading.Event(), False
        self._radio, self._name, self._devices, self._paths, self._met = "", "", (), {}, {}
        self._helper, self._searching = None, False
        self._reading = self._watched = self._looked = -1e9     # when somebody has last read the list, seen the home screen, and when this has looked
        self._until = 0.0                                       # how long phones can find the Raspberry Pi
        self._busy, self._note, self._good = "", "", True
        self._question = self._typing = ""
        self._arrived, self._loops = {}, {}                     # the last number of each device (see arrivals), and when it has changed
        self._links, self._again = None, 0.0                    # what is connected as the kernel sees it, and when to look once more
        self._stop = threading.Event()                          # somebody does not want to wait any longer
        self._quiet = 0.0                                       # until when nothing is searched for

    # -- for other threads --------------------------------------------------------------------
    @property
    def now(self):
        return Now(bool(self._radio), self._name, self._devices, self._searching, self.visible, self._busy, self._note, self._good, self._question, self._typing)

    @property
    def visible(self):
        return max(0, round(self._until - self._clock()))

    def watch(self):
        """The home screen is there and shows what is connected."""
        self._watched = self._clock()

    def look(self):
        """Somebody reads the list."""
        if self._clock() - self._reading > STAYS:
            self._note = ""         # old news
            self._wake.set()
        self._reading = self._clock()

    def pair(self, address):
        self._order(self._pair, address, busy="Pairing {}")

    def connect(self, address):
        self._order(self._connect, address, busy="Connecting {}")

    def disconnect(self, address):
        self._order(self._disconnect, address, busy="Disconnecting {}")

    def forget(self, address):
        self._order(self._forget, address, busy="Forgetting {}")

    def show(self, on):
        """Let a phone find the Raspberry Pi for a while, or stop that."""
        self._until = self._clock() + VISIBLE if on else 0.0
        self._order(self._show, on)

    def answer(self, yes):
        """Whether both show the same code."""
        if self._question:
            self._question = ""
            self._write("yes" if yes else "no")

    def cancel(self):
        self._stop.set()

    def _order(self, act, *words, busy=""):
        self._stop.clear()
        self._orders.append((act, words))
        self._busy, self._note = busy.format(self._called(words[0])) if busy else self._busy, ""
        self._wake.set()

    def close(self):
        self._over = True
        self._stop.set()
        self._wake.set()

    # -- the thread ------------------------------------------------------------------------------
    def run(self):
        if not (shutil.which(BUSCTL) and shutil.which(HELPER)):
            return
        said = ""
        while not self._over:
            try:
                self.step()
                said = ""
            except Exception as error:
                self._busy = ""
                if repr(error) != said:     # once is enough
                    said = repr(error)
                    log.exception("Bluetooth could not be looked after")
            self._wake.wait(0.5)
            self._wake.clear()
        self._rest()

    def step(self):
        while self._orders:
            act, words = self._orders.popleft()
            try:
                act(*words)
            finally:
                self._busy = self._question = self._typing = ""
                self._looked = -1e9
        self._count_loops()
        now, wanted = self._clock(), self.wanted
        if wanted and now - self._looked > EAGER or now - self._watched < STAYS and self._is_new(now):
            self._refresh()
        if self._until and not self.visible:
            self._show(False)
        if wanted and self._radio and (self.visible or now > self._quiet):
            self._search()
        elif self._helper:
            self._rest()

    def _is_new(self, now):
        """Whether something has come or gone. The kernel tells that for free. The names and the batteries come a moment later."""
        links = connections(), tuple(sorted(self._arrived.items()))
        if links != self._links:
            self._links, self._again = links, now + SOON
            return True
        if self._again and now >= self._again:
            self._again = 0.0
            return True
        return now - self._looked > CALM

    @property
    def wanted(self):
        return self._clock() - self._reading < STAYS or self.visible > 0

    # -- what there is -----------------------------------------------------------------------------
    def _refresh(self):
        self._looked, known = self._clock(), objects()
        radios = sorted((path for path, its in known.items() if ADAPTER in its), key=lambda path: (_built_in(path), path))
        self._radio = radios[0] if radios else ""
        if not radios:
            self._devices, self._paths = (), {}
            return
        facts = known[self._radio][ADAPTER]
        self._name = facts.get("Alias", "")
        if self.wanted and not facts.get("Powered") and not self._set(self._radio, ADAPTER, "Powered", True):
            self._say("Bluetooth is off, and cannot be switched on.", good=False)
        found, before = [], {device.address for device in self._devices if device.paired}
        for path, its in known.items():
            device = its.get(DEVICE)
            # One without a name is a device of somebody else that does not want to be found.
            if device is None or not path.startswith(f"{self._radio}/") or not (device.get("Paired") or len(device.get("Name", "")) > 1 and not NUMBER.fullmatch(device["Name"])):
                continue
            address = device["Address"]
            self._met.setdefault(address, len(self._met))
            self._paths[address] = path
            found.append(Device(address, device.get("Alias") or device.get("Name") or address, kind_of(device), bool(device.get("Paired")), bool(device.get("Connected")),
                                its.get(BATTERY, {}).get("Percentage")))
        # Nothing changes its place while somebody chooses, so what is near does not matter.
        self._devices = tuple(sorted(found, key=lambda device: (not device.connected, not device.paired, ORDER.index(device.kind), self._met[device.address])))
        fresh = next((device for device in found if device.paired and device.address not in before), None)
        if fresh is not None and self.visible:  # a phone has found the Raspberry Pi
            self._set(self._paths[fresh.address], DEVICE, "Trusted", True)
            self._show(False)
            self._say(f"{fresh.name} is paired.")

    def _called(self, address):
        return next((device.name for device in self._devices if device.address == address), "the device")

    def _kind(self, address):
        return next((device.kind for device in self._devices if device.address == address), "")

    def _is(self, address, what):
        """"paired" or "connected"."""
        self._refresh()
        return any(getattr(device, what) for device in self._devices if device.address == address)

    @staticmethod
    def _set(path, interface, name, value):
        kind, text = ("b", str(value).lower()) if isinstance(value, bool) else ("u", str(value))
        return ask("set-property", SERVICE, path, interface, name, kind, text) is not None

    def _say(self, note, good=True):
        self._busy, self._note, self._good = "", note, good

    # -- the helper ------------------------------------------------------------------------------------
    def _search(self):
        """Keep the search going."""
        if self._helper is None or self._helper.poll() is not None:
            self._rest()
            self._helper = helper()
            threading.Thread(target=self._hear, args=(self._helper,), daemon=True, name="pairing").start()
            self._write("default-agent")
        if not self._searching:
            self._write("scan on")
            self._searching = True

    def _pause(self):
        """Nothing connects well while the radio searches."""
        if self._searching:
            self._write("scan off")
            self._searching = False
            time.sleep(0.3)

    def _rest(self):
        old, self._helper, self._searching = self._helper, None, False
        if old is not None:
            old.kill()          # BlueZ ends a search together with the program that wanted it
            old.wait()
            old.stdin.close()
            if self._radio:
                self._set(self._radio, ADAPTER, "Pairable", False)

    def _write(self, line):
        try:
            self._helper.stdin.write(f"{line}\n")
            self._helper.stdin.flush()
        except (OSError, ValueError, AttributeError) as error:
            log.debug("the helper is gone: %s", error)

    def _hear(self, process):
        """What the helper says. A question has no end of the line."""
        text = ""
        try:
            while piece := process.stdout.read(1):
                text = (text + piece)[-300:]
                if piece in ":\n" and self._understand(COLORS.sub("", text)):
                    text = ""
        except (OSError, ValueError):
            pass    # it has been closed
        finally:
            process.stdout.close()

    def _understand(self, text):
        """Returns whether there was something in it."""
        if found := ASKS.search(text):
            if self.wanted:
                self._question = found[1]
            else:
                self._write("no")
        elif ALLOWS.search(text):
            # Nobody gets in without being asked for.
            self._write("yes" if self._busy or self.visible else "no")
        elif WANTS.search(text):
            self._write("0000")     # what all old devices without keys have
        elif found := TELLS.search(text):
            self._typing = found[1]
        elif ENDS.search(text):
            self._question = self._typing = ""
        else:
            return False
        return True

    # -- a device with another key -------------------------------------------------------------------------
    def _count_loops(self):
        """Whoever holds the pairing button of a paired controller makes it forget its key. The Raspberry Pi then calls it with the old one, twice a second and without an end."""
        now, fresh = self._clock(), arrivals()
        for address, number in fresh.items():
            if number != self._arrived.get(address, number):
                times = self._loops[address] = [then for then in self._loops.get(address, ()) if now - then < WITHIN] + [now]
                if len(times) >= LOOPS:
                    del self._loops[address]
                    self._pair_again(address)
        self._arrived.update(fresh)

    def _pair_again(self, address):
        self._refresh()
        device = next((device for device in self._devices if device.address == address and device.paired), None)
        if device is None:
            return
        log.warning("%s has another key now", device.name)
        self._forget(address)
        if device.kind != "pad":    # somebody has to want that
            self._say(f"{device.name} has forgotten this Raspberry Pi. Please pair it again.", good=False)
            return
        self._stop.clear()
        self._busy, self._note = f"Pairing {device.name} again", ""
        try:
            self._search()
            for _ in range(APPEARS):
                time.sleep(1.0)
                self._refresh()
                if any(found.address == address for found in self._devices):
                    self._pair(address)
                    return
            self._say(f"{device.name} has forgotten this Raspberry Pi. Hold its pairing button, then choose it here.", good=False)
        finally:
            self._busy = ""

    # -- changes ------------------------------------------------------------------------------------------
    def _wait_for(self, address, what, seconds):
        """Returns what went wrong, or nothing."""
        path = self._paths.get(address)
        if path is None:
            return "gone"
        with begin(path, what, seconds) as asked:
            while asked.poll() is None:
                if self._stop.wait(0.1):
                    asked.kill()
                    return "stopped"
            return "" if not asked.returncode else asked.stderr.read().strip() or "no answer"

    def _pair(self, address):
        self._search()              # for its questions
        self._pause()
        name = self._called(address)
        wrong = self._wait_for(address, "Pair", PAIRING)
        if wrong and "Already" not in wrong and not self._is(address, "paired"):
            log.warning("%s cannot be paired: %s", name, wrong)
            self._say("" if wrong == "stopped" else f"{name} has not answered. Put it into pairing mode again." if "imeout" in wrong
                      else f"Pairing {name} did not work. Put it into pairing mode again.", good=False)
            return
        self._set(self._paths[address], DEVICE, "Trusted", True)    # so that it may come back by itself
        kind = self._kind(address)
        if kind == "phone" or self._join(address):
            self._say(f"{name} is {'paired' if kind == 'phone' else 'connected'}.{' Now unplug its cable.' if kind == 'pad' and is_wired() else PLAYS if kind == 'sound' else ''}")
        elif kind == "sound":
            self._say(f"{name} is paired, but does not connect. Switch it off and on again.", good=False)
        else:
            self._say(f"{name} is paired. Press one of its buttons to connect it.")

    def _join(self, address):
        kind = self._kind(address)
        for _ in range(3):          # right after the pairing, some need a moment
            before = inputs()
            wrong = self._wait_for(address, "Connect", JOINING)
            if not wrong or self._is(address, "connected"):
                if kind not in ("pad", "keyboard", "mouse") or self._works(address, before):
                    if kind == "sound":
                        self._quiet = self._clock() + HUSH
                    return True
                wrong = "its buttons do not arrive"
                self._wait_for(address, "Disconnect", JOINING)
            if self._stop.wait(1.0):
                break
        log.warning("%s does not connect: %s", self._called(address), wrong)
        return False

    def _works(self, address, before):
        """Whether its buttons have arrived. A device can be connected without any. Not each one tells its address there, so any new one will do."""
        for _ in range(round(WAKES / 0.25)):
            if address in arrivals() or inputs() - before:
                return True
            if self._stop.wait(0.25):
                break
        return False

    def _restart(self):
        """The radio of a Raspberry Pi sometimes keeps a connection that is long gone, and nothing else ends that. Every other device comes back by itself."""
        log.warning("the Bluetooth radio starts again, because a connection does not end")
        nm.switch_bluetooth(False)
        self._set(self._radio, ADAPTER, "Powered", False)
        time.sleep(1.0)
        self._set(self._radio, ADAPTER, "Powered", True)
        self._searching = False
        time.sleep(1.0)
        nm.switch_bluetooth(True)

    def _connect(self, address):
        self._pause()
        name = self._called(address)
        if self._join(address):
            self._say(f"{name} is connected.{PLAYS if self._kind(address) == 'sound' else ''}")
        elif not self._stop.is_set():
            self._say(f"{name} does not answer. Switch it on, or forget it and pair it again.", good=False)

    def _disconnect(self, address):
        name = self._called(address)
        self._pause()
        self._wait_for(address, "Disconnect", JOINING)
        if self._is(address, "connected"):
            self._restart()
        self._say(f"{name} is not connected any more.")

    def _forget(self, address):
        name, path = self._called(address), self._paths.pop(address, None)
        if path is not None and ask("call", SERVICE, self._radio, ADAPTER, "RemoveDevice", "o", path) is not None:
            self._say(f"{name} is forgotten.")
        else:
            self._say(f"{name} could not be forgotten.", good=False)

    def _show(self, on):
        if not self._radio:
            self._refresh()
        if not on or not self._radio:
            self._until = 0.0
        if not self._radio:
            self._say("There is no Bluetooth in this Raspberry Pi.", good=False)
        else:
            if on:
                self._set(self._radio, ADAPTER, "DiscoverableTimeout", int(VISIBLE))
                self._set(self._radio, ADAPTER, "Pairable", True)
            self._set(self._radio, ADAPTER, "Discoverable", on)
