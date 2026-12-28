"""What somebody presses on the page that shows the display: a controller, a touch screen, a keyboard and a mouse that are not there.

For Linux they are one more controller, of the kind that every game knows, one more touch
screen, and so on. So they work in all apps, and none has to know. They come when somebody
wants to press something, and go when nobody has for a while. Each phone has a controller
of its own, so that several people can play together. All the others are there once for all.
"""

import logging
import os
from pathlib import Path
import struct
import threading
import time

try:
    from fcntl import ioctl
except ImportError:     # a workstation with Windows has no such devices
    ioctl = None

from . import letters

log = logging.getLogger(__name__)

DEVICE = "/dev/uinput"                  # the installer lets Pi Home use it
MOST = 4                                # controllers at once. No game here has more players
FINGERS = 10
KEYS = {"a": 0x130, "b": 0x131, "x": 0x133, "y": 0x134, "lb": 0x136, "rb": 0x137, "select": 0x13A, "start": 0x13B, "home": 0x13C, "ls": 0x13D, "rs": 0x13E}
TRIGGERS = {"lt": 2, "rt": 5}           # axes from 0 to 255
WAYS = {"left": (0x10, -1), "right": (0x10, 1), "up": (0x11, -1), "down": (0x11, 1)}
STICKS = {"left": (0, 1), "right": (3, 4)}              # the axes of each, from -32767 to 32767
WORDS = {*KEYS, *TRIGGERS, *WAYS}
_TOUCH, _SLOT, _ACROSS, _DOWN, _FINGER = 0x14A, 0x2F, 0x35, 0x36, 0x39      # what a touch screen tells
_CREATE, _DESTROY, _SETUP, _AXIS, _WHO = 0x5501, 0x5502, 0x405C5503, 0x401C5504, 0x8040552C
_EVENTS, _KEY, _MOVE, _ABS, _KIND = 0x40045564, 0x40045565, 0x40045566, 0x40045567, 0x4004556E
_EVENT = struct.Struct("llHHi")
BUTTONS, WHEEL = {"left": 0x110, "right": 0x111, "middle": 0x112}, 0x08         # of a mouse
SHIFTS = {29, 42, 54, 56, 100, 125}     # keys that change what others mean: they go down first
STROKE = 0.012                          # seconds that a key is down while a text is written, and until the next one. Some programs look only once for each picture, but no letter is lost for them
INPUTS, OPEN = Path("/sys/devices/virtual/input"), Path("/proc")
READY, SETTLED, SLOW = 1.0, 0.5, 5.0    # seconds that a new keyboard says nothing: at least so long, and so long after a program has opened it, and no longer than that. Nobody would hear it
AGAIN = 2.0                             # seconds until we look again whether somebody still hears it
LETS_GO = 1.2                           # seconds until everything is let go if the page says nothing: it may be gone
STAYS = 60.0                            # seconds without a word until the device goes


class Device:
    """Something that Linux believes to be there, while somebody uses it. ``keys``, ``axes`` and ``moves``: what it has. ``free``: its state while nobody touches it."""

    keys, axes, moves, direct, free = (), {}, (), False, None

    def __init__(self, path, name, maker=(3, 0x045E, 0x028E, 0x0110)):
        self.path, self.name, self.maker = path, name, maker
        self._device, self._state, self._said, self._since, self._lock = None, self.free, 0.0, 0.0, threading.Lock()

    @property
    def there(self):
        """Whether Linux has it at the moment."""
        return self._device is not None

    def tell(self, state):
        with self._lock:
            self._said = time.monotonic()
            if self._device is None and not self._begin():
                return False
            self._change(state)
        return True

    def _begin(self):
        try:
            device = os.open(self.path, os.O_WRONLY | os.O_NONBLOCK | os.O_CLOEXEC)
        except OSError as error:
            log.warning("no %s for the page: %s", self.name, error)
            return False
        try:
            for kind, there in (1, self.keys), (2, self.moves), (3, self.axes):
                if there:
                    ioctl(device, _EVENTS, kind)
            for move in self.moves:
                ioctl(device, _MOVE, move)
            for key in self.keys:
                ioctl(device, _KEY, key)
            for axis, (least, most) in self.axes.items():
                ioctl(device, _ABS, axis)
                ioctl(device, _AXIS, struct.pack("H2x6i", axis, 0, least, most, 0, 0, 0))
            if self.direct:
                ioctl(device, _KIND, 1)         # it lies on the picture, unlike the touchpad of a notebook
            ioctl(device, _SETUP, struct.pack("4H80sI", *self.maker, self.name.encode(), 0))
            ioctl(device, _CREATE)
        except OSError as error:
            log.warning("no %s for the page: %s", self.name, error)
            os.close(device)
            return False
        self._device, self._state, self._since = device, self.free, time.monotonic()
        threading.Thread(target=self._watch, args=(device,), daemon=True, name=self.name).start()
        return True

    def _change(self, state):
        """Tell Linux what has changed."""
        if state != self._state:
            events = self.events(self._state, state)
            self._state = state
            os.write(self._device, b"".join(_EVENT.pack(0, 0, *event) for event in (*events, (0, 0, 0))))

    def _rest(self):
        """The state once everything is let go."""
        return self.free

    def events(self, before, now):
        """[(kind, number, value)]"""
        raise NotImplementedError

    def _watch(self, device):
        """Lets go for somebody whose page is gone, and ends the device in the end."""
        while True:
            time.sleep(0.2)
            with self._lock:
                quiet = time.monotonic() - self._said
                if self._device != device:
                    return
                if quiet > LETS_GO:
                    self._change(self._rest())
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


class Pad(Device):
    """A controller of an Xbox 360 at USB, because everything has a map for that one."""

    keys = tuple(KEYS.values())
    axes = {0: (-32768, 32767), 1: (-32768, 32767), 2: (0, 255), 3: (-32768, 32767), 4: (-32768, 32767), 5: (0, 255), 0x10: (-1, 1), 0x11: (-1, 1)}
    free = frozenset(), (0, 0, 0, 0)

    def hold(self, words, sticks=None):
        """``words``: all buttons that are down now. ``sticks``: {"left" or "right": (x, y)} from -1 to 1, unless they rest."""
        sticks = sticks or {}
        return self.tell((frozenset(words) & WORDS, tuple(round(max(-1.0, min(1.0, place)) * 32767) for name in STICKS for place in sticks.get(name, (0, 0)))))

    def events(self, before, now):
        (held, leans), (words, places) = before, now
        found = [(1, KEYS[word], int(word in words)) for word in words ^ held if word in KEYS]
        found += [(3, TRIGGERS[word], 255 * (word in words)) for word in words ^ held if word in TRIGGERS]
        for axis in {WAYS[word][0] for word in words ^ held if word in WAYS}:
            found.append((3, axis, sum(way for word, (number, way) in WAYS.items() if number == axis and word in words)))
        axes = [axis for both in STICKS.values() for axis in both]
        return found + [(3, axis, place) for axis, old, place in zip(axes, leans, places, strict=True) if place != old]


class Glass(Device):
    """A touch screen. Its state is what lies on it: the place of each finger, or None."""

    WIDE = 4095
    keys, direct = (_TOUCH,), True
    axes = {0: (0, WIDE), 1: (0, WIDE), _SLOT: (0, FINGERS - 1), _ACROSS: (0, WIDE), _DOWN: (0, WIDE), _FINGER: (0, 65535)}
    free = (None,) * FINGERS

    def __init__(self, path):
        super().__init__(path, "Phone glass", (3, 0, 0, 1))
        self._slots, self._count, self._turn = {}, 0, threading.Lock()     # which slot each finger of each phone has

    def lay(self, who, fingers):
        """``fingers``: {number: (x, y)} of this phone, from 0 to 1."""
        with self._turn:
            names, state = {(who, number): place for number, place in fingers.items()}, list(self._state)
            self._slots = {name: slot for name, slot in self._slots.items() if state[slot] is not None}      # not those of a phone that has gone
            for name in [name for name in self._slots if name[0] == who and name not in names]:
                state[self._slots.pop(name)] = None
            for name, (x, y) in names.items():
                if name not in self._slots and len(self._slots) < FINGERS:
                    self._slots[name] = next(slot for slot in range(FINGERS) if slot not in self._slots.values())
                if name in self._slots:
                    state[self._slots[name]] = round(x * self.WIDE), round(y * self.WIDE)
            return self.tell(tuple(state))

    def events(self, before, now):
        found = []
        for slot, (old, place) in enumerate(zip(before, now, strict=True)):
            if old == place:
                continue
            found.append((3, _SLOT, slot))
            if old is None or place is None:
                self._count = (self._count + 1) % 65536
                found.append((3, _FINGER, -1 if place is None else self._count))
            if place is not None:
                found += [(3, _ACROSS, place[0]), (3, _DOWN, place[1])]
        first = next((place for place in now if place is not None), None)      # for programs that know only one finger
        if first is not None:
            found += [(3, 0, first[0]), (3, 1, first[1])]
        if any(before) != any(now):
            found.append((1, _TOUCH, int(any(now))))
        return found


class Typing(Device):
    """A keyboard. Its state is the numbers of the keys that are down. ``letters`` tells where a letter is (see letters.py)."""

    keys = tuple(sorted({*range(1, 89), 100, *letters.NAMED.values()}))         # and none that would turn anything off
    free = frozenset()

    def __init__(self, path):
        super().__init__(path, "Phone keyboard", (3, 0, 0, 1))
        self._holds, self._turn = {}, threading.Lock()       # the keys that each phone holds, and when it has said so
        self._heard = 0.0, 0.0          # (since when we have the keyboard that a program has heard, when that was)

    def hold(self, who, keys):
        with self._turn:
            now = time.monotonic()
            self._holds = {one: (held, said) for one, (held, said) in self._holds.items() if now - said < LETS_GO}      # not those of a page that has gone
            self._holds[who] = frozenset(keys) & frozenset(self.keys), now
            if keys:
                self._wait()
            return self.tell(frozenset().union(*(held for held, _ in self._holds.values())))

    def write(self, strokes):
        """``strokes``: [keys that go down together], one after the other. Whether all of them have arrived somewhere."""
        with self._turn:
            heard = self._wait(surely=True)
            for keys in strokes:
                if not self.tell(self._state | frozenset(keys)):
                    return False
                time.sleep(STROKE)
                self.tell(self._state - frozenset(keys))
                time.sleep(STROKE)
        return heard

    def _wait(self, *, surely=False):
        """Until a program hears this keyboard, if it is new. Otherwise the first letters would be lost, and Enter would send off the rest. Whether one does.
        ``surely``: look again if that has been a while, because the program may have ended."""
        if not self.tell(self._state):
            return False
        since, (known, when) = self._since, self._heard
        if known == since and not (surely and time.monotonic() > when + AGAIN):
            return True
        node, late = self._node(), False
        while not (heard := node is None or _is_open(node)) and time.monotonic() < since + SLOW:
            late = True
            self.tell(self._state)
            time.sleep(0.1)
        age = time.monotonic() - since
        time.sleep(max(0.0, READY - age, SETTLED if node and (late or age < READY + SETTLED) else 0.0))
        self._heard = since, time.monotonic() if heard else float("-inf")
        return heard

    def _node(self):
        """The file in /dev/input, or None if Linux does not say."""
        name = bytearray(64)
        try:
            ioctl(self._device, _WHO, name)
            return next((INPUTS / name.rstrip(b"\0").decode()).glob("event*")).name
        except (OSError, TypeError, ValueError, StopIteration):
            return None

    def events(self, before, now):
        """Shift goes down before the letter, and up after it."""
        return [(1, key, 0) for key in sorted(before - now, key=SHIFTS.__contains__)] + [(1, key, 1) for key in sorted(now - before, key=lambda key: key not in SHIFTS)]


def _is_open(node):
    """Whether a program has opened this input device. Those of other people do not tell."""
    for folder in OPEN.glob("[0-9]*/fd"):
        try:
            with os.scandir(folder) as files:
                if any(os.readlink(file.path) == f"/dev/input/{node}" for file in files):
                    return True
        except OSError:
            continue
    return False


class Mouse(Device):
    """A mouse that knows its place on the display, like that of a virtual computer. Its state: (x, y, the buttons that are down)."""

    WIDE = 32767
    keys, moves = tuple(BUTTONS.values()), (WHEEL,)
    axes = {0: (0, WIDE), 1: (0, WIDE)}
    free = 0, 0, frozenset()

    def __init__(self, path):
        super().__init__(path, "Phone mouse", (3, 0, 0, 1))

    def point(self, x, y, buttons, wheel=0):
        if not self.tell((round(x * self.WIDE), round(y * self.WIDE), frozenset(buttons) & BUTTONS.keys())):
            return False
        if wheel:
            with self._lock:
                if self._device is not None:
                    os.write(self._device, _EVENT.pack(0, 0, 2, WHEEL, wheel) + _EVENT.pack(0, 0, 0, 0, 0))
        return True

    def _rest(self):
        return *self._state[:2], frozenset()        # the pointer stays where it is

    def events(self, before, now):
        found = [(3, axis, now[axis]) for axis in (0, 1) if now[axis] != before[axis]]
        return found + [(1, BUTTONS[name], int(name in now[2])) for name in sorted(before[2] ^ now[2])]


class Hands:
    """One controller for each phone, and one touch screen, one keyboard and one mouse."""

    def __init__(self, path=DEVICE):
        self.path, self._pads, self._lock = path, {}, threading.Lock()
        self._glass, self._typing, self._mouse = Glass(path), Typing(path), Mouse(path)

    @property
    def there(self):
        """Whether pages can press buttons at all."""
        return os.access(self.path, os.W_OK)

    def player(self, who):
        """Which controller this phone has: 1 to 4, or 0."""
        pad = self._pads.get(who)
        return int(pad.name.split()[-1]) if pad is not None and pad.there else 0

    def hold(self, who, words, sticks=None):
        """What this phone presses at the moment. Nothing at all says that it may do so soon. False if there are enough controllers without it."""
        with self._lock:
            pad = self._pads.get(who)
            if pad is None:
                self._pads = {one: pad for one, pad in self._pads.items() if pad.there}
                if len(self._pads) >= MOST:
                    return False
                taken = {pad.name for pad in self._pads.values()}
                pad = self._pads[who] = Pad(self.path, next(name for name in (f"Phone {number}" for number in range(1, MOST + 1)) if name not in taken))
            return pad.hold(words, sticks)

    def touch(self, who, fingers):
        return self._glass.lay(who, fingers)

    def keys(self, who, names):
        return self._typing.hold(who, letters.held(names))

    def write(self, text):
        return self._typing.write(letters.strokes(text))

    def point(self, x, y, buttons, wheel=0):
        return self._mouse.point(x, y, buttons, wheel)

    def drop(self, who):
        """This phone may not press anything any more."""
        with self._lock:
            pad = self._pads.pop(who, None)
        if pad is not None:
            pad.close()

    def close(self):
        with self._lock:
            for pad in self._pads.values():
                pad.close()
            self._pads = {}
        for device in self._glass, self._typing, self._mouse:
            device.close()
