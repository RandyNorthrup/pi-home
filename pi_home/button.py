"""The home button: held for a second, it leads back from any app.

It is the button in the middle of a game controller (Xbox, PS), or the Windows
key of a keyboard, or "Back" on the remote control of a TV. The app has the
display, but every program may read the devices, so this works without any help
from the app.

The volume works in the same way, with the keys for it, or with "up" and "down"
while the home button is held.

And "right", held together with it for a moment, says yes to a phone that asks whether it may
come in (see watch.py). That only counts on a real controller: whoever holds one is here.

Together with any other button, or with the right stick, it belongs to the app and does not lead
back: Steam moves the mouse of the PC in this way, and a keyboard has the Windows key for that.
"""

import glob
import logging
import math
import os
from pathlib import Path
import selectors
import struct
import threading
import time

from . import remote

log = logging.getLogger(__name__)

EVENT = struct.Struct("@llHHi")         # struct input_event of the kernel
KEY, AXIS = 1, 3
HOME = {316, 172, 125, 126}             # BTN_MODE, KEY_HOMEPAGE, KEY_LEFTMETA, KEY_RIGHTMETA
VOLUME = {115: 5, 114: -5, 113: 0}      # KEY_VOLUMEUP, KEY_VOLUMEDOWN, KEY_MUTE: percent
CROSS = {544: -1, 545: 1}               # BTN_DPAD_UP and BTN_DPAD_DOWN. Most controllers have an axis for them
HAT = 17                                # ABS_HAT0Y
ASIDE, RIGHT = 16, 547                  # ABS_HAT0X and BTN_DPAD_RIGHT
MIDDLE = 316                            # the home button of a controller. A keyboard has none of these
STICKS = (3, 4), (2, 5)                 # ABS_RX and ABS_RY, or ABS_Z and ABS_RZ: the right stick. What has the first has its triggers at the second
FAR = 0.5                               # of the way from the middle to the edge
HOLD, LOOK = 1.0, 2.0                   # seconds
AGREE = 1.5                             # seconds that both are held for a yes
DEVICES = Path("/sys/class/input")
WHICH = 0x80604521                      # EVIOCGBIT for the keys of a device: a bit for each of the 768 that there are
WHERE, PLACES = 0x80184540, struct.Struct("@6i")        # EVIOCGABS for the axis 0, and its answer: where it is, the least, the most, and more


def is_useful(device):
    """Whether an open input device has one of these buttons. The kernel passes on no button that it does not list."""
    import fcntl
    try:
        keys = fcntl.ioctl(device, WHICH, bytes(96))
    except OSError as error:
        log.debug("cannot tell which buttons it has: %s", error)
        return True
    return any(keys[code // 8] >> code % 8 & 1 for code in HOME | VOLUME.keys())


def right_stick(device):
    """{axis: (the least, the most)}, both from where on it is far from the middle. Empty for what has no right stick."""
    import fcntl
    for pair in STICKS:
        try:
            ends = [PLACES.unpack(fcntl.ioctl(device, WHERE + axis, bytes(PLACES.size)))[1:3] for axis in pair]
        except OSError:                 # it has no axes at all, or is no input device
            return {}
        if all(most > least for least, most in ends):
            return {axis: ((least + most - FAR * (most - least)) / 2, (least + most + FAR * (most - least)) / 2) for axis, (least, most) in zip(pair, ends, strict=True)}
    return {}


def is_real(path):
    """Whether this is a thing that somebody can hold. Those of phones, and of other programs, are not (see hands.py)."""
    try:
        return "/devices/virtual/input/" not in f"{(DEVICES / os.path.basename(path)).resolve(strict=True).as_posix()}/"
    except OSError:
        return False


def _made(about):
    """Tells a device from the one that had the same path before."""
    return about.st_ino, about.st_ctime_ns


class HomeButton(threading.Thread):
    """``pressed`` is set when it has been held. ``volume`` is called with percent to add. Zero: mute. ``agree`` is called for a yes."""

    def __init__(self, pattern="/dev/input/event*", volume=lambda by: None, agree=lambda: None):
        super().__init__(daemon=True, name="home button")
        self.volume, self.agree = volume, agree
        self._yes = {}                      # path: since when "right" is held together with the button
        self.remote_at = -math.inf          # when somebody has last pressed something on the remote control of the TV
        self.pattern, self.pressed, self._over = pattern, threading.Event(), False
        self._devices, self._down = {}, {}  # path: file, and (path, key): since when
        self._remotes = set()               # the paths that belong to a TV
        self._sticks, self._leaning = {}, set()     # path: see right_stick, and (path, axis) of those that are far from the middle now
        self._others = {}                   # path: see _made. These have no button for this. The motion sensors of a controller tell something hundreds of times a second

    def run(self):
        with selectors.DefaultSelector() as selector:
            looked = 0.0
            while not self._over:
                now = time.monotonic()
                if now - looked > LOOK:
                    looked = now
                    self._look(selector)
                if selector.get_map():
                    for key, _ in selector.select(0.1):
                        self._read(selector, key)
                else:
                    time.sleep(0.1)
                if any(time.monotonic() - since > HOLD for since in self._down.values()):
                    self._down.clear()
                    self.pressed.set()
                for path in [path for path, since in self._yes.items() if time.monotonic() - since > AGREE]:
                    del self._yes[path]
                    if is_real(path):
                        self.agree()
            for file in self._devices.values():
                os.close(file)

    def _look(self, selector):
        """Controllers and keyboards may come at any time."""
        for path in set(glob.glob(self.pattern)) - self._devices.keys():
            try:
                if self._others.get(path) == _made(os.stat(path)):
                    continue
                file = os.open(path, os.O_RDONLY | getattr(os, "O_NONBLOCK", 0))
            except OSError as error:
                log.debug("cannot listen to %s: %s", path, error)
                continue
            from_tv = remote.is_remote(file)
            if not from_tv and not is_useful(file):
                self._others[path] = _made(os.fstat(file))
                os.close(file)
                continue
            try:
                selector.register(file, selectors.EVENT_READ, path)
            except (OSError, ValueError) as error:
                log.debug("cannot listen to %s: %s", path, error)
                os.close(file)
                continue
            self._devices[path] = file
            self._sticks[path] = right_stick(file)
            if from_tv:
                self._remotes.add(path)

    def _read(self, selector, key):
        path = key.data
        try:
            data = os.read(key.fd, EVENT.size * 64)
        except BlockingIOError:
            return
        except OSError:
            data = b""
        if not data:  # unplugged
            selector.unregister(key.fd)
            os.close(self._devices.pop(path))
            self._remotes.discard(path)
            self._down = {held: since for held, since in self._down.items() if held[0] != path}
            self._yes.pop(path, None)
            self._sticks.pop(path, None)
            self._leaning = {one for one in self._leaning if one[0] != path}
            return
        for _, _, kind, code, value in EVENT.iter_unpack(data[:len(data) // EVENT.size * EVENT.size]):
            if kind == KEY and path in self._remotes:
                self.remote_at = time.monotonic()
            if kind == AXIS and code == ASIDE or kind == KEY and code == RIGHT:
                if value == 1 and (path, MIDDLE) in self._down:
                    self._down[path, MIDDLE] = math.inf         # it no longer leads home
                    self._yes[path] = time.monotonic()
                elif value != 1:
                    self._yes.pop(path, None)
            elif kind == KEY and code == MIDDLE and not value:
                self._yes.pop(path, None)
            if kind == KEY and value == 1 and code not in HOME or kind == AXIS and self._leans(path, code, value):
                self._down.update({held: math.inf for held in self._down if held[0] == path})       # both together belong to the app
            if kind == KEY and (code in HOME or code == remote.BACK and path in self._remotes):
                if value == 1:
                    self._down[path, code] = time.monotonic()
                elif value == 0:
                    self._down.pop((path, code), None)
            elif kind == KEY and code in VOLUME:
                if value and (value == 1 or VOLUME[code]):      # it repeats while it is held
                    self.volume(VOLUME[code])
            elif value and (kind == AXIS and code == HAT or kind == KEY and code in CROSS and value == 1):
                held = [one for one in self._down if one[0] == path]
                if held:
                    self._down.update(dict.fromkeys(held, math.inf))    # it no longer leads home
                    self.volume(-10 * (value if kind == AXIS else CROSS[code]))

    def _leans(self, path, axis, value):
        """Whether somebody has just moved the right stick away from the middle. One that leans already says nothing: somebody plays with it and wants to go home."""
        if axis not in self._sticks.get(path, {}):
            return False
        least, most = self._sticks[path][axis]
        before = (path, axis) in self._leaning
        (self._leaning.discard if least < value < most else self._leaning.add)((path, axis))
        return not before and (path, axis) in self._leaning

    def close(self):
        self._over = True
