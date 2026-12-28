"""What is plugged in at the moment: a display, and controllers."""

import functools
from pathlib import Path
import re
import struct
import time

SCREENS = Path("/sys/class/drm")
INPUTS = Path("/proc/bus/input/devices")
WORD = struct.calcsize("l") * 8         # bits in each number of that list
TV = 0x1E                               # the bus of the line to a TV. It is always there, with or without a remote control
LETTERS, TOUCHED, DIRECT = frozenset({16, 28, 30, 57}), 0x14A, 1        # Q, Enter, A and space. A finger is down. It lies on the picture
PARTS = re.compile(r"controller|gamepad|joystick|dualsense|dualshock|playstation|xbox|valve|steam|nintendo|joy-?con|motion sensors", re.IGNORECASE)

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
