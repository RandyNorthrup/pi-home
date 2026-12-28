"""What is plugged in at the moment: a display, and controllers."""

from pathlib import Path
import re
import time

SCREENS = Path("/sys/class/drm")
INPUTS = Path("/proc/bus/input/devices")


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


def controllers():
    """How many real ones there are. Those of phones do not count (see hands.py)."""
    try:
        blocks = INPUTS.read_text(encoding="utf-8", errors="replace").split("\n\n")
    except OSError:
        return 0
    return sum(bool(re.search(r"Handlers=.*\bjs\d", block)) and "Sysfs=/devices/virtual/input/" not in block for block in blocks)


def awake():
    """For how many seconds the Raspberry Pi has had power."""
    return time.clock_gettime(time.CLOCK_BOOTTIME) if hasattr(time, "CLOCK_BOOTTIME") else 1e9
