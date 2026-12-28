"""Files on their way out, to a phone or a computer.

The page asks for a file with a sealed message, and gets an address that nobody can guess.
It is good once, for this file and this device, and only for as long as it is in use. The
browser gets the file there like any other download: straight to its own disk, however large
it is. After a lost connection it goes on where it stopped, and some get several parts at once.

A browser never shows such a file as a page, because the page for files is at the same
address, and what is in a file comes from anywhere.
"""

from dataclasses import dataclass, field
import logging
import os
import re
import secrets
import socket
import threading
import time
from urllib.parse import quote

from .files import Refused, relieve

log = logging.getLogger(__name__)

PIECE = 1024 * 1024         # bytes after which it counts how far it is
WAITS = 120.0               # seconds until somebody has to begin, such as after the question of an iPhone, and seconds that a download may pause
BACK = 5.0                  # seconds after which a connection that was lost does not come back any more
TOGETHER = 4                # files on their way out at the same time
KNOWN = 40                  # files of which a page can still ask how it went
RANGE = re.compile(r"bytes=(\d{1,15})-(\d{0,15})")


@dataclass
class Gift:
    folder: str
    name: str
    size: int
    mark: str               # another one as soon as somebody has changed the file
    who: str                # the address of the device
    id: str = field(default_factory=lambda: secrets.token_urlsafe(18))
    used: float = 0.0
    began: bool = False
    over: bool = False      # somebody has stopped it
    lines: dict = field(default_factory=dict)       # the connections, and the part of the file that each has sent: [begin, end]
    sent: list = field(default_factory=list)        # the same of those that have ended, in their order in the file

    @property
    def have(self):
        """Bytes that are on their way or there."""
        return sum(end - begin for begin, end in joined([*self.sent, *self.lines.values()]))

    @property
    def whole(self):
        return self.began and self.have >= self.size


class Giving:
    """Everything here may be called by any thread."""

    def __init__(self, files, clock=time.monotonic):
        self.files, self.clock, self._gifts, self._lock = files, clock, {}, threading.Lock()

    def offer(self, folder, name, who):
        """What the page has to know to get a file."""
        with self.files.open(folder, name) as file:
            size, mark = facts(file)
        with self._lock:
            if sum(self._state(gift) in ("waits", "goes") for gift in self._gifts.values()) >= TOGETHER:
                raise Refused(f"{TOGETHER} files are on their way already. Get this one when one of them is there.")
            gift = Gift(folder, name, size, mark, who, used=self.clock())
            self._gifts[gift.id] = gift
            while len(self._gifts) > KNOWN:
                del self._gifts[next(iter(self._gifts))]
        return {"id": gift.id, "name": name, "size": size, "address": f"/get/{gift.id}"}

    def _state(self, gift):
        if gift.lines:
            return "goes"
        if gift.whole:
            return "done"
        return "stopped" if gift.over or self.clock() - gift.used > (BACK if gift.began else WAITS) else "goes" if gift.began else "waits"

    def states(self, numbers):
        """How it goes with these files: {id: {state, have}}."""
        with self._lock:
            return {gift.id: {"state": self._state(gift), "have": gift.have} for gift in map(self._gifts.get, numbers) if gift is not None}

    def stop(self, number):
        with self._lock:
            gift = self._gifts.get(number)
            lines = list(gift.lines) if gift is not None else ()
            if gift is not None:
                gift.over = True
        for line in lines:
            hang_up(line)

    def find(self, number, who):
        """The file at this address, or None if it is not good, or not good anymore: once all of the file has gone out, nobody gets it there again."""
        with self._lock:
            gift = self._gifts.get(number)
            return gift if gift is not None and gift.who == who and not gift.whole and not gift.over and self._state(gift) != "stopped" else None

    def send(self, gift, handler, wanted):
        """Answer a browser. ``wanted``: the part of the file that it asks for, as it says it."""
        with self.files.open(gift.folder, gift.name) as file:
            if facts(file) != (gift.size, gift.mark):
                raise Refused("This file has changed.")
            begin, end = part(wanted, gift.size)
            handler.send_response(200 if begin is None else 206)
            if begin is not None:
                handler.send_header("Content-Range", f"bytes {begin}-{end - 1}/{gift.size}")
            begin = begin or 0
            for name, value in (("Content-Type", "application/octet-stream"), ("Content-Length", str(end - begin)), ("Accept-Ranges", "bytes"), ("ETag", f'"{gift.mark}"'), ("Cache-Control", "no-store"),
                                ("X-Content-Type-Options", "nosniff"), ("Content-Security-Policy", "sandbox; default-src 'none'"), ("Content-Disposition", f"attachment; filename*=UTF-8''{quote(gift.name, safe='')}")):
                handler.send_header(name, value)
            handler.end_headers()
            if handler.command != "HEAD":
                self._pour(gift, handler.connection, file, begin, end)

    def _pour(self, gift, line, file, at, end):
        gone = [at, at]
        with self._lock:
            gift.began, gift.lines[line] = True, gone
        try:
            line.settimeout(WAITS)
            while at < end and not gift.over:
                count = line.sendfile(file, at, min(PIECE, end - at))
                if not count:       # somebody has made the file shorter
                    break
                gone[1] = at = at + count
                gift.used = self.clock()
                relieve(file.fileno(), at)
        except OSError as error:    # the browser has stopped it, or the connection is lost
            log.debug("%s: %s", gift.name, error)
        finally:
            with self._lock:
                del gift.lines[line]
                gift.sent, gift.used = joined([*gift.sent, gone]), self.clock()


def facts(file):
    """(size, mark) of an open file."""
    found = os.fstat(file.fileno())
    return found.st_size, f"{found.st_ino:x}-{found.st_size:x}-{found.st_mtime_ns:x}"


def joined(parts):
    """The same parts of a file, without those that are there twice."""
    found = []
    for begin, end in sorted(parts):
        if found and begin <= found[-1][1]:
            found[-1][1] = max(end, found[-1][1])
        else:
            found.append([begin, end])
    return found


def part(wanted, size):
    """(begin, end) of what a browser asks for. The begin is None if it wants all, or if this is no part that makes sense."""
    found = RANGE.fullmatch(wanted or "")
    if found is None or int(found[1]) >= size:
        return None, size
    end = min(size, int(found[2]) + 1) if found[2] else size
    return (int(found[1]), end) if end > int(found[1]) else (None, size)


def hang_up(line):
    try:
        line.shutdown(socket.SHUT_RDWR)
    except OSError:
        pass
