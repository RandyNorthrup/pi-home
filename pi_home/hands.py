"""A controller that is not there: whoever looks from a phone or a computer presses its buttons on the page.

For Linux it is one more controller, of the kind that every game knows. So it works in
all apps, and none has to know. It comes when somebody wants to press something, and it
goes when nobody has for a while.
"""

import logging
import os
import struct
import threading
import time

try:
    from fcntl import ioctl
except ImportError:     # a workstation with Windows has no such controllers
    ioctl = None

log = logging.getLogger(__name__)

DEVICE = "/dev/uinput"                  # the installer lets Pi Home use it
NAME = b"Phone"
BUS, MAKER, KIND, VERSION = 3, 0x045E, 0x028E, 0x0110       # a controller of an Xbox 360 at USB. Everything has a map for that one
KEYS = {"a": 0x130, "b": 0x131, "x": 0x133, "y": 0x134, "lb": 0x136, "rb": 0x137, "select": 0x13A, "start": 0x13B, "home": 0x13C}
TRIGGERS = {"lt": 2, "rt": 5}           # axes from 0 to 255
WAYS = {"left": (0x10, -1), "right": (0x10, 1), "up": (0x11, -1), "down": (0x11, 1)}
WORDS = {*KEYS, *TRIGGERS, *WAYS}
_CREATE, _DESTROY, _SETUP, _AXIS = 0x5501, 0x5502, 0x405C5503, 0x401C5504
_EVENTS, _KEY, _ABS = 0x40045564, 0x40045565, 0x40045567
_EVENT = struct.Struct("llHHi")
LETS_GO = 1.2                           # seconds until everything is let go if the page says nothing: it may be gone
STAYS = 60.0                            # seconds without a word until the controller goes


class Hands:
    """``hold`` tells which buttons are down at the moment."""

    def __init__(self, path=DEVICE):
        self.path, self._device, self._held, self._said = path, None, frozenset(), 0.0
        self._lock, self._thread = threading.Lock(), None

    @property
    def there(self):
        """Whether pages can press buttons at all."""
        return os.access(self.path, os.W_OK)

    def hold(self, words):
        """``words``: all buttons that are down now. An empty set lets them go, and says that somebody may press something soon."""
        words = frozenset(words) & WORDS
        with self._lock:
            self._said = time.monotonic()
            if self._device is None and not self._begin():
                return False
            self._press(words)
        return True

    def _begin(self):
        try:
            device = os.open(self.path, os.O_WRONLY | os.O_NONBLOCK | os.O_CLOEXEC)
        except OSError as error:
            log.warning("no controller for the page: %s", error)
            return False
        try:
            for kind in (1, 3):
                ioctl(device, _EVENTS, kind)
            for key in (*KEYS.values(), 0x13D, 0x13E):
                ioctl(device, _KEY, key)
            for axis, least, most in (*((number, -32768, 32767) for number in (0, 1, 3, 4)), (2, 0, 255), (5, 0, 255), (0x10, -1, 1), (0x11, -1, 1)):
                ioctl(device, _ABS, axis)
                ioctl(device, _AXIS, struct.pack("H2x6i", axis, 0, least, most, 0, 0, 0))
            ioctl(device, _SETUP, struct.pack("4H80sI", BUS, MAKER, KIND, VERSION, NAME, 0))
            ioctl(device, _CREATE)
        except OSError as error:
            log.warning("no controller for the page: %s", error)
            os.close(device)
            return False
        self._device, self._held = device, frozenset()
        self._thread = threading.Thread(target=self._watch, args=(device,), daemon=True, name="hands")
        self._thread.start()
        return True

    def _press(self, words):
        """Tell Linux what has changed."""
        if words == self._held:
            return
        changes = [(1, KEYS[word], int(word in words)) for word in words ^ self._held if word in KEYS]
        changes += [(3, TRIGGERS[word], 255 * (word in words)) for word in words ^ self._held if word in TRIGGERS]
        for axis in {WAYS[word][0] for word in words ^ self._held if word in WAYS}:
            changes.append((3, axis, sum(way for word, (number, way) in WAYS.items() if number == axis and word in words)))
        self._held = words
        os.write(self._device, b"".join(_EVENT.pack(0, 0, *change) for change in (*changes, (0, 0, 0))))

    def _watch(self, device):
        """Lets go for somebody whose page is gone, and ends the controller in the end."""
        while True:
            time.sleep(0.2)
            with self._lock:
                quiet = time.monotonic() - self._said
                if self._device != device:
                    return
                if quiet > LETS_GO:
                    self._press(frozenset())
                if quiet > STAYS:
                    self._end()
                    return

    def _end(self):
        device, self._device = self._device, None
        try:
            ioctl(device, _DESTROY)
        finally:
            os.close(device)

    def close(self):
        with self._lock:
            if self._device is not None:
                self._end()
