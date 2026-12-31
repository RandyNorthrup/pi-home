"""What is plugged in at the moment: a display, and controllers."""

import contextlib
import functools
import logging
import os
from pathlib import Path
import re
import struct
import threading
import time

log = logging.getLogger(__name__)

SCREENS = Path("/sys/class/drm")
INPUTS = Path("/proc/bus/input/devices")
WORD = struct.calcsize("l") * 8         # bits in each number of that list
TV = 0x1E                               # the bus of the line to a TV. It is always there, with or without a remote control
LETTERS, TOUCHED, DIRECT = frozenset({16, 28, 30, 57}), 0x14A, 1        # Q, Enter, A and space. A finger is down. It lies on the picture
PARTS = re.compile(r"controller|gamepad|joystick|dualsense|dualshock|playstation|xbox|valve|steam|nintendo|joy-?con|motion sensors", re.IGNORECASE)

CARDS, OPEN = "/dev/dri/card", Path("/proc/self/fd")
CONNECTOR = struct.Struct("4Q12I")       # drm_mode_get_connector in drm_mode.h of Linux: four addresses, how many modes, properties and encoders, the encoder, the connector ...
GET_CONNECTOR = 0xC0000000 | CONNECTOR.size << 16 | 0x64 << 8 | 0xA7
AGAIN = 10.0                            # seconds until the next look at what is plugged in

FIRST = 900.0                           # seconds after the power came in which somebody without a display may still be looking for the way in


def display():
    """Whether somebody can see the picture at the Raspberry Pi. If nobody can tell, it says yes.

    The installer makes the Raspberry Pi draw in any case (see eye.sh), so Linux always
    believes in a display at HDMI. But only a real one tells who made it.
    """
    known = False
    for place in SCREENS.glob("card*-*"):
        if "Writeback" in place.name:
            continue
        try:
            there, maker = (place / "status").read_text().strip() == "connected", (place / "edid").read_bytes()
        except OSError:
            continue
        known = True
        if there and (maker or "HDMI" not in place.name):
            return True
    return not known


def look_again():
    """Let Linux read anew what is plugged in at HDMI. Only the program that has the display at the moment can ask for that.

    Linux does so by itself only when a program begins to draw. A TV that comes later is not known then: phones need
    no code as if nobody could see one, and no sound goes there, because Linux thinks that it has no speakers.
    """
    numbers = []
    for place in SCREENS.glob("card*-HDMI*"):
        with contextlib.suppress(OSError, ValueError):
            numbers.append(int((place / "connector_id").read_text()))
    if not numbers:
        return
    import fcntl
    for line in OPEN.iterdir():
        with contextlib.suppress(OSError):      # one that is not open any more, or a card without a display
            if os.readlink(line).startswith(CARDS):
                for number in numbers:          # "0 modes" means: look for yourself. Who does not have the display gets the old answer
                    fcntl.ioctl(int(line.name), GET_CONNECTOR, bytearray(CONNECTOR.pack(*[0] * 8, number, *[0] * 7)))


class Plug:
    """As long as nothing is known about a display at HDMI, look again every few seconds.

    That happens beside the pictures, because it takes a while. Once a display has told who it is, nobody asks any
    more: an answer that gets lost on the way would only take its sound away.
    """

    def __init__(self, look=look_again, *, clock=time.monotonic):
        self._look, self._clock, self._next, self._work = look, clock, 0.0, None

    def look(self):
        """Call this often, but only while the display is ours."""
        if self._clock() >= self._next and (self._work is None or not self._work.is_alive()):
            self._next = self._clock() + AGAIN
            if speakers() is None:
                self._work = threading.Thread(target=self._again, name="plug", daemon=True)
                self._work.start()

    def _again(self):
        try:
            self._look()
        except OSError as error:
            log.info("cannot look what is plugged in: %s", error)
        if speakers() is not None:
            log.info("a display has been plugged in")

    def rest(self):
        """Wait until nobody looks any more. The next program gets the display only after that."""
        if self._work is not None:
            self._work.join(3)


def speakers():
    """Whether a display is there that can play sound. It says so itself.

    None: no display says anything about itself. Then Linux takes it for a monitor of the old kind, and lets nobody
    play anything there (vc4_hdmi_audio_can_stream in the driver of the Raspberry Pi).
    """
    found = None
    for place in SCREENS.glob("card*-HDMI*"):
        try:
            words = (place / "edid").read_bytes()
        except OSError:
            continue
        # Behind the first 128 bytes there are more blocks. One of the kind 2 has a bit for sound, or a list with a part of the kind 1.
        if len(words) < 128 * (1 + (words[126] if len(words) > 126 else 1)) and words:
            return True     # only a part of it can be read
        if any(words[start] == 2 and (words[start + 3] & 0x40 or 1 in _parts(words[start:start + 128])) for start in range(128, len(words) - 127, 128)):
            return True
        found = False if words else found
    return found


def _parts(block):
    """The kinds of what a display lists in this block."""
    at, end = 4, min(block[2], 127)
    while at < end:
        yield block[at] >> 5
        at += 1 + (block[at] & 31)


def _bits(text):
    """The numbers of the bits in a line such as "fffbc0 0 0 3ff". Each part has as many as a word of this system."""
    return {place * WORD + bit for place, part in enumerate(reversed(text.split())) for bit in range(WORD) if int(part, 16) >> bit & 1}


def _kind(block):
    """What somebody has in the hands: "controller", "keyboard", "mouse" or "touch". Or "" for everything else that Linux lists.

    Many things call themselves a keyboard and are none: the line to the TV, audio interfaces,
    webcams and headphones with a button or two. So one has to have letters. What this
    program has made itself is for phones (see hands.py), and no app has a hand either.
    """
    lines = dict(re.findall(r"^\w: (\w+)=(.*)$", block, re.MULTILINE))
    bus, hears, name = re.search(r"Bus=(\w+)", block), lines.get("Handlers", ""), lines.get("Name", "")
    if "/devices/virtual/input/" in lines.get("Sysfs", "") or bus and int(bus[1], 16) == TV:
        return ""
    if re.search(r"\bjs\d", hears):
        return "controller"
    try:
        keys, traits = _bits(lines.get("KEY", "")), _bits(lines.get("PROP", ""))
    except ValueError:
        return ""
    if LETTERS <= keys:
        return "keyboard"
    if PARTS.search(name):      # the touchpad of a controller, or its sensors
        return ""
    if TOUCHED in keys and DIRECT in traits:
        return "touch"
    return "mouse" if re.search(r"\bmouse\d", hears) and keys else ""


@functools.lru_cache(4)
def _kinds(text):
    return tuple(filter(None, map(_kind, text.split("\n\n"))))


def inputs():
    """What people can press, move or touch at the Raspberry Pi itself, as one word for each device."""
    try:
        return _kinds(INPUTS.read_text(encoding="utf-8", errors="replace"))
    except OSError:
        return ()


def controllers():
    """How many real ones there are. Those of phones do not count (see hands.py)."""
    return inputs().count("controller")


def is_new():
    """Whether the Raspberry Pi has just got power and has no display. Somebody may want to reach it with a phone for the first time, or again after everything else has gone wrong."""
    return awake() < FIRST and not display()


def awake():
    """For how many seconds the Raspberry Pi has had power."""
    return time.clock_gettime(time.CLOCK_BOOTTIME) if hasattr(time, "CLOCK_BOOTTIME") else 1e9
