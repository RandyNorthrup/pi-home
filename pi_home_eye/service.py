"""Shows the video to everybody who is connected, and ends when nobody is.

systemd listens at the socket, and starts this with the first who connects. Everybody
gets a line with facts about the video, then the beginning of an MP4 file, and then one
piece after the other (see film.py). Whoever cannot keep up misses something instead of
seeing everything later and later, and the video gets smaller for a while.
"""

from collections import deque, namedtuple
import json
import logging
import os
import select
import socket
import time

from .display import Display
from .encoder import Encoder
from .film import Film
from .kernel import Trouble
from .painter import Painter

log = logging.getLogger(__name__)

Kind = namedtuple("Kind", "size rate best")      # rate: pictures a second, or a part of what the display shows if that is less. best: bits a second
LARGE, SMALL = Kind((1280, 720), 30, 5_000_000), Kind((640, 360), 15, 1_200_000)      # to play with, and a picture to keep an eye on, which leaves the graphics chip to the app
LEAST = 700_000             # bits a second
BEHIND = 0.4                # seconds of video that wait for somebody: then the video gets smaller
LOST = 1.5                  # seconds of video that wait for somebody: they go, and it goes on with the newest picture
CALM = 8.0                  # seconds without trouble until the video gets better again
PATIENCE = 10.0             # seconds without anybody until the program ends
MOMENT = 0.5                # seconds for which the size of the display counts. It hardly ever changes
AGAIN = 0.25                # seconds until a picture is drawn once more although its buffer has the same number: some programs draw into one buffer all the time
TURNS = 3                   # after every how many pictures of the video one in between is looked at
HANDED_IN = 0.004           # seconds after which an app has handed in its next picture, unless it is a slow one
BUFFERS = 4
MOST = 8                    # people at the same time


class Viewer:
    """Somebody who looks. Nobody waits for them."""

    def __init__(self, line):
        self.line, self._waiting, self.size, self.ready = line, deque(), 0, False       # ready: has got the beginning
        line.setblocking(False)
        line.setsockopt(socket.SOL_SOCKET, socket.SO_SNDBUF, 64 * 1024)

    def give(self, piece):
        self._waiting.append(memoryview(piece))
        self.size += len(piece)

    def drop(self):
        """Forget what waits, except for a piece that is on its way."""
        first = self._waiting[0] if self._waiting and self._waiting[0].obj is not None and len(self._waiting[0]) != len(self._waiting[0].obj) else None
        self._waiting.clear()
        self.size = 0
        if first is not None:
            self._waiting.append(first)
            self.size = len(first)

    def push(self):
        """Send what goes at the moment. Returns whether they are still there."""
        try:
            while self._waiting:
                sent = self.line.send(self._waiting[0])
                self.size -= sent
                if sent < len(self._waiting[0]):
                    self._waiting[0] = self._waiting[0][sent:]
                    break
                self._waiting.popleft()
        except BlockingIOError:
            pass
        except OSError:
            return False
        return True

    @property
    def waits(self):
        return bool(self._waiting)

    def is_gone(self):
        """They never say anything. So if there is something to read, it is the end."""
        try:
            return not self.line.recv(64)
        except BlockingIOError:
            return False
        except OSError:
            return True


class Quality:
    """How many bits a second the video may have. The slowest who looks decides."""

    def __init__(self, best=LARGE.best):
        self.best = self.now = best
        self._changed = self._trouble = -1e9

    def ask(self, waiting, now):
        """``waiting`` is what waits for the slowest, in seconds of video. Returns a new number, or None if it stays."""
        if waiting > BEHIND:
            self._trouble = now
            if self.now > LEAST and now - self._changed > 1:
                return self._set(max(LEAST, self.now * 0.7), now)
        elif self.now < self.best and now - max(self._trouble, self._changed) > CALM:
            return self._set(min(self.best, self.now * 1.25), now)
        return None

    def _set(self, value, now):
        self.now, self._changed = int(value // 25_000 * 25_000), now
        return self.now


class Service:
    def __init__(self, listener, display=None, *, kind=LARGE, painter=Painter, encoder=Encoder):
        self.listener, self.display, self.kind = listener, display or Display(), kind
        listener.setblocking(False)
        self.painter = painter(*kind.size, BUFFERS)
        self.encoder = encoder(*kind.size, self.painter.targets, rate=kind.rate, bitrate=kind.best)
        self.film, self.quality, self.viewers = Film(*kind.size), Quality(kind.best), []
        self._shown, self._last, self._crtc, self._goal = None, None, 0, 0     # what the last picture was made of, and in which buffer it is
        self._size, self._hertz, self._step, self._until = None, 0.0, 1, 0.0   # of the display, every how many of its pictures one is wanted, and until when that counts
        self._drawn, self._busy = 0.0, 0.0      # when the last picture was drawn, and until when each one is drawn although the numbers of the buffers are the same
        self._same, self._turn = False, 0       # whether they are the same now, and how many pictures ago somebody looked in between

    def run(self):
        """Until nobody has looked for a while."""
        alone = time.monotonic()
        while time.monotonic() - alone < PATIENCE:
            when, length = self._wait()
            self._picture(when)
            self._glance(when)
            self._serve(when, length)
            if self.viewers:
                alone = time.monotonic()

    # -- pictures -------------------------------------------------------------------------
    def _wait(self):
        """Until the display shows the next picture that is wanted. Returns when that was, and how long a picture lasts."""
        try:
            if not self._crtc:
                _, self._crtc = self.display.layers()
            if not self._crtc:
                raise OSError
            if time.monotonic() > self._until:
                *self._size, self._hertz = self.display.size(self._crtc)
                self._step, self._until = max(1, round(self._hertz / self.kind.rate)), time.monotonic() + MOMENT
            if not self._goal:
                self._goal = self.display.count(self._crtc) + 1 - self._step
            self._goal += self._step
            when, shown = self.display.wait(self._crtc, self._goal)
            if shown > self._goal + 1:          # one too late is no reason to lose the rhythm
                self._goal = shown
            return when, self._step / self._hertz
        except OSError:                     # nobody has the display: one app has ended, and the next has not begun
            self._crtc = self._goal = 0
            self._same, self._until = False, 0.0
            time.sleep(1 / self.kind.rate)
            return time.monotonic(), 1 / self.kind.rate

    def _picture(self, when):
        self.encoder.back()
        free = [number for number in self.encoder.free if number != self._last]
        if not free or not self.viewers:
            return
        try:
            before, (layers, self._crtc) = self._crtc, self.display.layers()
            if self._crtc != before:
                self._goal, self._until = 0, 0.0
            size = tuple(self._size if self._crtc == before else self.display.size(self._crtc)[:2]) if self._crtc else self.kind.size
        except OSError:
            layers, size = [], self.kind.size
        self._same = (layers, size) == self._shown
        if self._same and when > self._busy and when - self._drawn < AGAIN and self._last in self.encoder.free:
            self.encoder.put(self._last, when)      # nothing has changed, as far as anybody can tell. That costs next to nothing
            return
        pictures = []
        try:
            for layer in layers:
                pictures.append((layer, self.display.picture(layer.fb)))
            self.painter.paint(free[0], pictures, size)
        except PermissionError:
            raise
        except (OSError, Trouble) as error:         # the app has just thrown this buffer away
            log.debug("one picture is missing: %s", error)
            return
        finally:
            for _, picture in pictures:
                for fd in picture.fds:
                    os.close(fd)
        self._shown, self._last, self._drawn = (layers, size), free[0], when
        self.encoder.put(free[0], when)

    def _glance(self, when):
        """Look at a picture that does not get into the video. An app with two buffers shows one, then the other, and
        whoever only looks at every second picture always sees the same number. So this looks at one in between, and twice:
        the number changes as soon as the app hands in its next picture, which it does shortly after the last one is shown."""
        self._turn = (self._turn + 1) % TURNS
        if self._same and self._crtc and self.viewers and self._step > 1 and not self._turn:
            shown = sorted(layer.fb for layer in self._shown[0])
            try:
                self.display.wait(self._crtc, self._goal + 1)
                if self.display.numbers() == shown:
                    time.sleep(HANDED_IN)
                    if self.display.numbers() == shown:
                        return
                self._busy = when + AGAIN
            except OSError:                 # the app has just ended
                log.debug("nothing to look at")

    # -- people ---------------------------------------------------------------------------
    def _serve(self, when, length):
        """Hand on what comes out of the encoder, until it is time for the next picture."""
        until = when + length - 0.002
        while True:
            left = until - time.monotonic()
            readable, writable, _ = select.select([self.listener, self.encoder.fd, *(one.line for one in self.viewers)], [one.line for one in self.viewers if one.waits], [], max(0, left))
            if self.listener in readable:
                self._welcome()
            if self.encoder.fd in readable:
                self._deliver(length)
            for one in list(self.viewers):
                if one.line in readable and one.is_gone() or one.line in writable and not one.push():
                    self._leave(one)
            if left <= 0:
                break
        waiting = max((one.size for one in self.viewers), default=0) * 8 / self.quality.now
        change = self.quality.ask(waiting, when)
        if change:
            log.info("the video now has %.1f Mbit/s", change / 1e6)
            self.encoder.quality(change)

    def _deliver(self, length):
        """What has come out of the encoder goes on its way at once."""
        for data, key, at in self.encoder.take():
            self._hand_on(self.film.add(data, key, at, length), key)
        for one in list(self.viewers):
            if not one.push():
                self._leave(one)

    def _welcome(self):
        try:
            line, _ = self.listener.accept()
        except OSError:
            return
        if len(self.viewers) >= MOST:
            line.close()
            return
        if not self.viewers:
            self.film.pause()
        self.viewers.append(Viewer(line))
        self._shown, self._same = None, False       # the display may have shown a lot since somebody has looked
        self.encoder.begin_again()
        log.info("%d looking", len(self.viewers))

    def _leave(self, one):
        one.line.close()
        self.viewers.remove(one)
        log.info("%d looking", len(self.viewers))

    def _hand_on(self, piece, key):
        for one in self.viewers:
            if one.size * 8 / self.quality.now > LOST:
                one.drop()
                one.lost = True
                self.encoder.begin_again()
            if not one.ready or getattr(one, "lost", False):
                if not key or not self.film.begin:
                    continue
                if not one.ready:
                    one.give(json.dumps({"codecs": self.film.codecs, "width": self.film.width, "height": self.film.height}).encode() + b"\n" + self.film.begin)
                one.ready, one.lost = True, False
            one.give(piece)

    def close(self):
        for one in self.viewers:
            one.line.close()
        self.encoder.close()
        self.display.close()


def listener(path=None):
    """The socket that systemd has opened, or one of its own at ``path``, to try this."""
    if path is None:
        if os.environ.get("LISTEN_FDS") != "1":
            raise SystemExit("systemd starts this. To try it: python3 -m pi_home_eye [--small] SOCKET")
        return socket.socket(fileno=3)
    line = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    line.bind(path)
    line.listen(MOST)
    return line
