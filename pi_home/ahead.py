"""Reads what an app needs for its start from the card before somebody starts it.

A big program like Chromium needs 180 MB of the card for its start, and a card gives about
20 MB in a second. What has been read stays in memory as long as nobody else needs that,
so the first start after the power came takes more than twice as long as the next one: 19
seconds instead of 7 for YouTube on a Raspberry Pi 3. But most of the time somebody looks at
the home screen for a while first, and then the card has nothing to do. Reading takes 11
seconds, and then the first start takes 8.

While an app is on for the first time, this looks which parts of its programs and libraries
its processes use, and writes the list down. The list belongs to exactly these files. After an
update there is a new one. Nothing of what an app stores is in it, only the program itself
and what belongs to the system.

The card belongs to everybody else first. Nothing is read while another app is on, while
the power is too low or the store has something to do, and never so much that something
else would have to leave the memory. Only when somebody starts the app before all is read,
the rest comes as fast as the card can: one part after the other is much faster than what
a program does that jumps around in its files.
"""

import contextlib
import ctypes
import json
import logging
import mmap
import os
from pathlib import Path
import platform
import re
import struct
import threading
import time

log = logging.getLogger(__name__)

FOLDER = ".cache/pi_home/ahead"
FORM, LAST = 1, "last"          # of the lists, and the file with the name of the app that was used last
STEADY = 1.0                    # seconds that a tile has to be chosen
AWAKE = 30.0                    # seconds after the start of Pi Home, when everything else has started, too
GROWN = 40.0                    # seconds after which an app has everything that it needs
PIECE = 256 << 10               # bytes in one go. An app that starts waits for one of them at most, 12 milliseconds
GRID = 64 << 10                 # bytes of a piece in the lists. Around a page that somebody needs, the system also gives the others of its 64 KB
LEAST = 64 << 10                # bytes below which a file is not worth a line
MOST = 320 << 20                # bytes for one app
ROOM = 250 << 20                # bytes that stay free
SYSTEM = "/usr/", "/lib/", "/opt/"
MEMORY = Path("/proc/meminfo")
IDLE, NORMAL = 3 << 13, 2 << 13 | 4         # the class of those who get the card when nobody else wants it, and the usual one
CALLS = {("arm", 4): 314, ("aarch64", 4): 314, ("aarch64", 8): 30, ("x86_64", 8): 251}       # ioprio_set


def rank(value):
    """When the card comes to this thread: IDLE or NORMAL. The processor has almost nothing to do with it."""
    machine = re.match(r"aarch64|arm|", platform.machine())[0] or platform.machine()
    number = CALLS.get((machine, struct.calcsize("P")))
    if number and os.name == "posix":
        with contextlib.suppress(OSError, AttributeError):
            ctypes.CDLL(None, use_errno=True).syscall(number, 1, 0, value)


def free():
    """Bytes of memory that nobody would miss."""
    try:
        return int(re.search(r"MemAvailable:\s*(\d+) kB", MEMORY.read_text(encoding="ascii"))[1]) << 10
    except (OSError, TypeError):
        return 0


# -- what an app has loaded --------------------------------------------------------------------------
def family(number, *, proc=Path("/proc")):
    """The numbers of this process and of all that it has started."""
    children = {}
    for file in proc.glob("[0-9]*/stat"):
        with contextlib.suppress(OSError, ValueError, IndexError):
            children.setdefault(int(file.read_text(encoding="utf-8", errors="replace").rpartition(")")[2].split()[1]), []).append(int(file.parent.name))
    found = [number]
    for one in found:               # it grows meanwhile
        found += children.get(one, [])
    return found


def used(numbers, folder, *, proc=Path("/proc")):
    """{path: numbers of its pieces of GRID bytes} that these processes have in memory, of files of the system and of the folder of the app."""
    found, places, page = {}, (*SYSTEM, f"{folder}/"), mmap.PAGESIZE
    each = GRID // page
    for number in numbers:
        with contextlib.suppress(OSError):          # it has ended, or it belongs to somebody else
            maps = (proc / str(number) / "maps").read_text(encoding="utf-8", errors="replace").splitlines()
            with open(proc / str(number) / "pagemap", "rb", buffering=0) as pages:
                for line in maps:
                    where, _, start, _, _, path = (*line.split(maxsplit=5), "")[:6]
                    if not path.startswith(places) or ".." in path:
                        continue
                    first, last = (int(end, 16) // page for end in where.split("-"))
                    pages.seek(first * 8)
                    marks = pages.read((last - first) * 8)[7::8]        # 8 bytes for each page. The highest bit says that it is there
                    at = int(start, 16) // page
                    here = found.setdefault(path, set())
                    for piece in range(at // each, (at + len(marks) - 1) // each + 1):
                        if max(marks[max(0, piece * each - at):(piece + 1) * each - at]) > 127:
                            here.add(piece)
    return found


def parts(pieces, size):
    """[[from, bytes]] of a file that has this size. Pieces beside each other become one part."""
    found = []
    for piece in sorted(pieces):
        start, end = piece * GRID, min(size, (piece + 1) * GRID)
        if found and sum(found[-1]) == start:
            found[-1][1] = end - found[-1][0]
        elif start < end:
            found.append([start, end - start])
    return found


# -- the list ------------------------------------------------------------------------------------------
def _mark(path):
    about = os.stat(path)
    return [about.st_size, about.st_mtime_ns]


def _is_list(data):
    return isinstance(data, dict) and data.get("form") == FORM and isinstance(data.get("files"), list) and all(
        isinstance(path, str) and isinstance(mark, list) and all(isinstance(start, int) and isinstance(size, int) and start >= 0 and size > 0 for start, size in parts)
        for path, mark, parts in data["files"])


class Ahead:
    """``choose`` says which tile somebody looks at, ``play`` and ``rest`` that an app begins and has ended. ``low()`` is whether the power is too low."""

    def __init__(self, *, low=lambda: False, clock=time.monotonic, folder=None):
        self.folder, self.low, self.clock = folder or Path.home() / FOLDER, low, clock
        self._chosen, self._since, self.busy = None, clock(), False      # busy: somebody else needs the card
        self._playing = None    # (app, number of its process, since when) while one is on
        self._begun, self._left, self._rank = clock(), None, None        # left: (app, what still has to be read of it, since when, [bytes])
        self._done, self._new = set(), set()    # numbers of apps: in memory already, and without a list
        self._bell, self._over = threading.Event(), False
        self.last, self._written = None, ""     # the app that was used last, and which one the card knows

    def start(self):
        if hasattr(os, "preadv"):
            threading.Thread(target=self._work, name="ahead", daemon=True).start()

    # -- what the home screen says. All of this returns at once ------------------------------------------
    def know(self, apps):
        """These apps are there. After the power came, this finds the one that was used last."""
        if self.last is None:
            with contextlib.suppress(OSError):
                name = (self.folder / LAST).read_text(encoding="utf-8")
                self.last = next((app for app in apps if app.id == name), None)

    def choose(self, app, *, busy=False):
        """This tile is chosen now, or none."""
        self.busy = busy
        if (app and app.id) != (self._chosen and self._chosen.id):
            self._chosen, self._since = app, self.clock()

    def play(self, app, number):
        """An app begins."""
        self._playing = app, number, self.clock()
        self._bell.set()

    def rest(self):
        """It has ended."""
        self.last, self._playing = self._playing[0] if self._playing else self.last, None
        self._chosen, self._since = None, self.clock()
        self.forget()

    def forget(self):
        """Something large was on, and nobody knows what it has pushed out of the memory."""
        self._done.clear()
        self._bell.set()

    @property
    def reading(self):
        """Whether an app is being read. One that was left half read because somebody went on to another tile does not count."""
        left, first = self._left, self._next()
        return left is not None and first is not None and left[0] == first.id and not self.low()

    def close(self):
        self._over = True
        self._bell.set()

    # -- the thread -----------------------------------------------------------------------------------------
    def _work(self):
        while not self._over:
            try:
                self.turn()
            except (OSError, ValueError) as error:
                log.info("nothing is read ahead: %s", error)
                self._left = None
            self._bell.wait(0.25)
            self._bell.clear()

    def turn(self):
        """Do what is due now."""
        app, playing = self._next(), self._playing         # the app may end at any moment
        if app is None or playing is not None and playing[0] is not app:
            return
        if playing is not None and self._written != app.id:
            self._written = app.id
            with contextlib.suppress(OSError):
                self.folder.mkdir(parents=True, exist_ok=True)
                (self.folder / LAST).write_text(app.id, encoding="utf-8")
        if app.id not in self._done:
            self._set(NORMAL if playing else IDLE)
            if not self._must_stop(app):
                self._read(app)
        elif app.id in self._new and playing is not None and self.clock() - playing[2] >= GROWN:
            self._set(IDLE)
            self._new.discard(app.id)
            self.learn(app, playing[1])

    def _set(self, value):
        if value != self._rank:
            self._rank = value
            rank(value)

    def _next(self):
        """The app that comes first now, or None."""
        playing, chosen, now = self._playing, self._chosen, self.clock()
        if playing is not None:
            return playing[0]
        if chosen is not None and now - self._since >= STEADY and chosen.id not in self._done:
            return chosen
        if self.last is not None and now - self._begun >= AWAKE and self.last.id not in self._done:
            return self.last
        return None

    def _must_stop(self, app):
        """Whether something else is more important now."""
        first = self._next()
        return self._over or first is None or first.id != app.id or self._playing is None and (self.busy or self.low())

    def _file(self, app):
        return self.folder / f"{app.id}.json"

    def _parts(self, app):
        """[(path, [(from, bytes)])] or None if there is no list, or one for other files."""
        try:
            data = json.loads(self._file(app).read_text(encoding="utf-8"))
            if not _is_list(data) or any(_mark(path) != mark for path, mark, _ in data["files"]):
                return None
        except (OSError, ValueError, TypeError):
            return None
        return [(path, parts) for path, _, parts in data["files"]]

    # -- reading ----------------------------------------------------------------------------------------------
    def _read(self, app):
        if self._left is None or self._left[0] != app.id:
            parts = self._parts(app)
            if not parts:
                self._done.add(app.id)
                self._new.add(app.id)
                return
            self._new.discard(app.id)
            self._left = app.id, self._pieces(parts, min(MOST, free() - ROOM)), self.clock(), [0]
        _, pieces, since, count = self._left
        for size in pieces:
            count[0] += size
            if self._must_stop(app):
                return                      # and go on there later
        self._left = None
        self._done.add(app.id)
        log.info("%s: %d MB of it are in memory, after %.1f s", app.name, count[0] >> 20, self.clock() - since)

    @staticmethod
    def _pieces(parts, budget):
        """Read one piece after another, and give the size of each."""
        room = bytearray(PIECE)
        for path, places in parts:
            line = os.open(path, os.O_RDONLY | os.O_CLOEXEC)
            try:
                os.posix_fadvise(line, 0, 0, os.POSIX_FADV_RANDOM)       # exactly what is in the list
                for start, size in places:
                    for at in range(start, start + size, PIECE):
                        some = min(PIECE, start + size - at)
                        if budget < some:
                            return
                        budget -= some
                        os.preadv(line, [memoryview(room)[:some]], at)
                        yield some
            finally:
                os.close(line)

    # -- learning -----------------------------------------------------------------------------------------------
    def learn(self, app, number):
        """Write down which parts of its files an app that is on has in memory."""
        began, files = self.clock(), []
        found = used(family(number), app.folder)
        if self._playing is None or self._over:
            return False                    # it has ended meanwhile, perhaps before all was seen
        for path, pieces in sorted(found.items()):
            with contextlib.suppress(OSError):          # after an update an app may still use a file that is gone
                mark = _mark(path)
                if mark[0] >= LEAST and pieces:
                    files.append([path, mark, parts(pieces, mark[0])])
        size = sum(part[1] for _, _, parts in files for part in parts)
        if not files or size > MOST:
            log.info("%s: no list, %d MB are too much", app.name, size >> 20)
            return False
        self.folder.mkdir(parents=True, exist_ok=True)
        fresh = self._file(app).with_suffix(".new")
        try:
            fresh.write_text(json.dumps({"form": FORM, "files": files}), encoding="utf-8")
            fresh.replace(self._file(app))
        except OSError:                     # the card is full. It goes without a list
            fresh.unlink(missing_ok=True)
            raise
        log.info("%s: %d MB in %d files belong to its start. Looking took %.1f s", app.name, size >> 20, len(files), self.clock() - began)
        return True
