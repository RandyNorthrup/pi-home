"""The home button: held for a second, it leads back from any app.

It is the button in the middle of a game controller (Xbox, PS), or the Windows
key of a keyboard, or "Back" on the remote control of a TV. The app has the
display, but every program may read the devices, so this works without any help
from the app.
"""

import glob
import logging
import os
import selectors
import struct
import threading
import time

from . import remote

log = logging.getLogger(__name__)

EVENT = struct.Struct("@llHHi")         # struct input_event of the kernel
KEY = 1
HOME = {316, 172, 125, 126}             # BTN_MODE, KEY_HOMEPAGE, KEY_LEFTMETA, KEY_RIGHTMETA
HOLD, LOOK = 1.0, 2.0                   # seconds


class HomeButton(threading.Thread):
    """``pressed`` is set when it has been held."""

    def __init__(self, pattern="/dev/input/event*"):
        super().__init__(daemon=True, name="home button")
        self.pattern, self.pressed, self._over = pattern, threading.Event(), False
        self._devices, self._down = {}, {}  # path: file, and (path, key): since when
        self._remotes = set()               # the paths that belong to a TV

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
            for file in self._devices.values():
                os.close(file)

    def _look(self, selector):
        """Controllers and keyboards may come at any time."""
        for path in set(glob.glob(self.pattern)) - self._devices.keys():
            try:
                file = os.open(path, os.O_RDONLY | getattr(os, "O_NONBLOCK", 0))
                selector.register(file, selectors.EVENT_READ, path)
            except (OSError, ValueError) as error:
                log.debug("cannot listen to %s: %s", path, error)
                continue
            self._devices[path] = file
            if remote.is_remote(file):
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
            return
        for _, _, kind, code, value in EVENT.iter_unpack(data[:len(data) // EVENT.size * EVENT.size]):
            if kind == KEY and (code in HOME or code == remote.BACK and path in self._remotes):
                if value == 1:
                    self._down[path, code] = time.monotonic()
                elif value == 0:
                    self._down.pop((path, code), None)

    def close(self):
        self._over = True
