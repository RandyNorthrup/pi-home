"""Whether the Raspberry Pi gets enough power, what draws from it, and a test for that.

When the voltage at its input falls below about 4.6 V, a Raspberry Pi goes on at less
than half of its speed. Nothing on the display tells why: games and shows stutter,
cameras and sound drop out, and people blame the program. The system knows it to two
seconds, so Pi Home says it.
"""

from dataclasses import dataclass
import logging
import os
from pathlib import Path
import select
import subprocess
import sys
import threading
import time

log = logging.getLogger(__name__)

SENSORS, DEVICES = Path("/sys/class/hwmon"), Path("/sys/bus/usb/devices")
CAMERAS, MODEL = Path("/sys/class/video4linux"), Path("/proc/device-tree/model")

WORTH = 6.0             # seconds without enough power that are worth a word. A single drop when something is plugged in is not
RECENT = 1800.0         # for how many seconds it is news
SHARE = 0.05            # of the time of an app, from which on it has suffered
MUCH = 100              # milliamperes of a device that count. Every device may have as much without asking
TRIAL = 15.0            # seconds of the test
SLOW = "The Raspberry Pi then slows down: games and shows stutter, cameras and sound drop out."
WEAK = "Often it is only the cable: a long, thin or worn one takes voltage away."
BUILT_IN = {("0424", "1-1"), ("0424", "1-1.1"), ("2109", "1-1")}     # maker and place of the hubs on the boards of Raspberry Pis


@dataclass(frozen=True)
class Draw:
    """Something at the USB that asks for a good part of the power."""

    name: str
    most: int           # milliamperes


def ampere():
    """What the power supply for this model has to give, as its maker says."""
    try:
        model = MODEL.read_text(encoding="utf-8", errors="replace")
    except OSError:
        model = ""
    return next((need for name, need in (("Pi 5", "5 A"), ("Pi 4", "3 A"), ("Zero 2", "2 A")) if name in model), "2.5 A")


def draws():
    """[Draw], the hungriest first. What hangs on a hub with a power supply of its own does not count."""
    def read(place, name):
        try:
            return (place / name).read_text(encoding="utf-8", errors="replace").strip()
        except OSError:
            return ""

    def feeds(name):
        """Whether this is a hub that somebody has plugged in, with a power supply of its own."""
        place = DEVICES / name
        kind = read(place, "bmAttributes")
        return bool(kind) and int(kind, 16) & 0x40 and (read(place, "idVendor"), name) not in BUILT_IN

    found = []
    for place in sorted(DEVICES.glob("*-*")):
        most = read(place, "bMaxPower").removesuffix("mA")
        if ":" in place.name or read(place, "bDeviceClass") == "09" or not most.isdigit() or int(most) < MUCH:
            continue
        port, *ways = place.name.split(".")
        if not any(feeds(".".join([port, *ways[:number]])) for number in range(len(ways))):
            found.append(Draw(" ".join(read(place, "product").split())[:40] or "A device without a name", int(most)))
    return sorted(found, key=lambda draw: -draw.most)


def minutes(seconds):
    return f"{round(seconds)} seconds" if seconds < 90 else f"{round(seconds / 60)} minutes"


class Supply:
    """Listens to the alarm of the system. ``there`` is False on computers that have none."""

    def __init__(self):
        self.file = next((place.parent / "in0_lcrit_alarm" for place in SENSORS.glob("*/name") if self._is_ours(place)), None)
        self.low, self.last = False, None       # last: the time of the day when the power was short, for people
        self.began = time.monotonic()
        self.testing, self.found = None, ""     # testing: when the test began. found: what it has shown
        self._fine = float("-inf")                        # when a test has last shown that there is enough. What was before is no news any more
        self._spells, self._lock = [], threading.Lock()       # [from, to] of each time without enough power. to is None while it lasts
        self._over = threading.Event()

    @staticmethod
    def _is_ours(place):
        try:
            return place.read_text().strip() == "rpi_volt"
        except OSError:
            return False

    @property
    def there(self):
        return self.file is not None

    def start(self):
        if self.there:
            threading.Thread(target=self._listen, daemon=True, name="supply").start()

    def stop(self):
        self._over.set()

    def _listen(self):
        """The system wakes this up when the alarm changes, so listening costs nothing. A look now and then is only for safety."""
        try:
            with self.file.open() as alarm:
                bell = select.poll() if hasattr(select, "poll") else None
                if bell is not None:
                    bell.register(alarm, select.POLLPRI | select.POLLERR)
                while not self._over.is_set():
                    alarm.seek(0)
                    self.hear(alarm.read().strip() == "1")
                    if bell is None:
                        self._over.wait(2)
                    else:
                        bell.poll(30_000)
        except OSError as error:
            log.warning("nobody can tell whether there is enough power: %s", error)

    def hear(self, low, now=None):
        """The alarm says so."""
        now = time.monotonic() if now is None else now
        with self._lock:
            if low == self.low:
                return
            self.low = low
            if low:
                self._spells.append([now, None])
            else:
                self._spells[-1][1] = now
            self.last = time.time()
            del self._spells[:-500]
        log.info("too little power" if low else "enough power again")

    def short(self, since=float("-inf"), now=None):
        """For how many seconds there was not enough power after ``since``."""
        now = time.monotonic() if now is None else now
        with self._lock:
            return sum(max(0.0, (now if end is None else end) - max(since, begin)) for begin, end in self._spells)

    @property
    def is_news(self):
        """Whether it is worth a word on the home screen."""
        now = time.monotonic()
        return self.there and self.short(max(now - RECENT, self._fine), now) >= WORTH

    def suffered(self, since):
        """For how many seconds an app that began then did not get enough power, if that is worth a word. Otherwise 0."""
        now = time.monotonic()
        short = self.short(since, now)
        return short if short >= max(WORTH, SHARE * (now - since)) else 0.0

    # -- in words -----------------------------------------------------------------------------
    def state(self):
        if self.low:
            return "Too little power right now."
        short = self.short()
        if short < WORTH:
            return "Enough power."
        return f"Too little power for {minutes(short)}, the last time at {time.strftime('%I:%M %p', time.localtime(self.last)).lstrip('0')}."

    @staticmethod
    def tips(found):
        """[sentence], in the order to try them. ``found``: from draws()

        The supply and its cable come first: if one of them is too weak, it often is so for the Raspberry Pi alone, as soon as it has to work hard.
        """
        hub = f"Still too little? Put {'it' if len(found) == 1 else 'them'} on a USB hub with its own supply"
        return [f"Try another cable, then a supply with 5.1 V, {ampere()} or more", *([hub] if found else [])]

    def help(self):
        """[sentence] for the pages. They do not tell what is plugged in, because everybody in the network can read them."""
        found = draws()
        draw = [f"What is plugged in at the USB may draw up to {sum(draw.most for draw in found)} mA."] if found else []
        supply, *hub = (f"{tip}." for tip in self.tips(found))
        return [SLOW, supply, WEAK, *draw, *hub]

    # -- the test ----------------------------------------------------------------------------------
    @property
    def left(self):
        """Seconds until the test is over, or 0."""
        return 0.0 if self.testing is None else max(0.0, TRIAL - (time.monotonic() - self.testing))

    def test(self):
        """Keep everything busy for a while, and see whether the voltage holds."""
        if self.testing is None and self.there:
            self.testing, self.found = time.monotonic(), ""
            threading.Thread(target=self._test, daemon=True, name="supply test").start()

    def _test(self):
        began, helpers = self.testing, []
        quiet = {"stdin": subprocess.DEVNULL, "stdout": subprocess.DEVNULL, "stderr": subprocess.DEVNULL}
        try:
            for command in [[sys.executable, "-c", "while True: pass"]] * (os.cpu_count() or 1) + [looking(place) for place in cameras()]:
                try:
                    helpers.append(subprocess.Popen(["nice", "-n", "15", *command] if os.name == "posix" else command, **quiet))
                except OSError as error:
                    log.info("the test goes on without %s: %s", command[0], error)
            while time.monotonic() - began < TRIAL and not self._over.is_set():
                self._over.wait(0.2)
        finally:
            for helper in helpers:
                helper.kill()
                helper.wait()
        short = self.short(began)
        if not short:
            self._fine = time.monotonic()
        self.found = f"Test: too little, for {round(short)} of {round(TRIAL)} seconds." if short else "Test: enough, also with everything busy."
        log.info("%s", self.found)
        self.testing = None


def cameras():
    """[/dev/video...] of webcams. They take the most while they send a picture. One that is in use says no by itself."""
    found = {}
    for place in sorted(CAMERAS.glob("video*"), key=lambda place: (len(place.name), place.name)):
        try:
            device = (place / "device").resolve()
        except OSError:
            continue
        if "/usb" in device.as_posix():
            found.setdefault(device, f"/dev/{place.name}")
    return list(found.values())


def looking(camera):
    """The command that lets a webcam send pictures. Nobody sees or keeps them."""
    return ["v4l2-ctl", "-d", camera, "--set-fmt-video=width=1280,height=720,pixelformat=MJPG", "--stream-mmap=3", "--stream-count=900"]
