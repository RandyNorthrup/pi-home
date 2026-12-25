"""Keeps the text console of Linux off the display while one program hands it to the next."""

import contextlib
import glob
import logging
import os
import sys

log = logging.getLogger(__name__)

TTY = "/dev/tty1"
CARDS = "/dev/dri/card*"
KDSETMODE, KD_TEXT, KD_GRAPHICS = 0x4B3A, 0, 1
DROP_MASTER = 0x641F


def hold_cards():
    """Open the graphics cards, but leave the display to others.

    Once nobody has a card open, Linux shows its console again, with a mode that
    is not quite the one of the apps. A projector or TV would then lose the
    signal for a moment each time that one app follows another.
    """
    import fcntl
    held = []
    for path in sorted(glob.glob(CARDS)):
        try:
            card = os.open(path, os.O_RDWR | os.O_CLOEXEC)
        except OSError as error:
            log.info("cannot hold %s: %s", path, error)
            continue
        held.append(card)
        with contextlib.suppress(OSError):  # whoever opens it first owns the display, and gives it back with this
            fcntl.ioctl(card, DROP_MASTER)
    return held


@contextlib.contextmanager
def quiet():
    """The console stays black until this ends. Without the right to do that, everything works as usual."""
    tty, cards = None, []
    if sys.platform == "linux":
        import fcntl
        try:
            tty = os.open(TTY, os.O_RDWR | os.O_NOCTTY | os.O_CLOEXEC)
            os.write(tty, b"\033[2J\033[H\033[?25l")
            fcntl.ioctl(tty, KDSETMODE, KD_GRAPHICS)
        except OSError as error:
            log.info("the console stays as it is: %s", error)
        cards = hold_cards()
    try:
        yield
    finally:
        for card in cards:
            os.close(card)
        if tty is not None:
            with contextlib.suppress(OSError):
                fcntl.ioctl(tty, KDSETMODE, KD_TEXT)
                os.write(tty, b"\033[?25h")
            os.close(tty)
