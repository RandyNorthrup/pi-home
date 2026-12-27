"""The page that shows the display of the Raspberry Pi, for when there is none, or for somebody who is not in front of it.

It has a server of its own at port 8082, and that one stays when an app gets the display
and port 8080. The video comes from a small service of the system that does nothing else
(see pi_home_eye). Pi Home only lets people in and hands the video on, as it comes.

The sound comes separately, as it is, because that costs less than packing it (see sound.py).

Whoever wants to look needs the code from the display once. A phone may then be
remembered (see phones.py). The page can also press the buttons of a controller (hands.py).
What the page asks for is sealed like on the other pages. The video itself is not.
"""

import json
import logging
from pathlib import Path
import re
import secrets
import select
import socket
import threading
import time

from . import presence
from .hands import FINGERS, STICKS, Hands
from .phones import Phones
from .server import ASSETS, WEB, Handler, Server
from .sound import Copy

log = logging.getLogger(__name__)

PORT = 8082
EYE = Path("/run/pi-home-eye.sock")     # where the video comes from, see scripts/eye.sh
RETRY = 3.0             # seconds until the port is tried again
TICKET = 20.0           # seconds that an address for the video is good for, and only once
START = 15.0            # seconds that the video may take to begin
CHUNK = 65_536
FRAME = 4               # bytes of the sound that belong together: two sides with 16 bits
KEPT = 96 * 1024        # bytes that the system may hold back for a slow phone. More would only make the video late
PAGES = {
    "/": (WEB / "watch.html", "text/html; charset=utf-8"), "/watch.js": (WEB / "watch.js", "text/javascript; charset=utf-8"), "/hear.js": (WEB / "hear.js", "text/javascript; charset=utf-8"), "/weak.js": (WEB / "weak.js", "text/javascript; charset=utf-8"), "/watch.css": (WEB / "watch.css", "text/css; charset=utf-8"),
    "/home.css": (WEB / "home.css", "text/css; charset=utf-8"), "/door.js": (WEB / "door.js", "text/javascript; charset=utf-8"), "/nacl.js": (WEB / "nacl.js", "text/javascript; charset=utf-8"),
    "/home-medium.ttf": (ASSETS / "MPLUS1p-Medium.ttf", "font/ttf"), "/home-bold.ttf": (ASSETS / "MPLUS1p-Bold.ttf", "font/ttf"),
}


class Viewing(Handler):
    policy = Handler.policy + "; media-src blob:"       # that is how a page gives a video to the player
    sealed = *Handler.sealed, "/api/return"

    @staticmethod
    def supply_words(watch):
        return watch.supply.help() if watch.supply is not None and watch.supply.is_news else []

    def do_GET(self):
        watch, (path, _, words) = self.server.page, self.path.partition("?")
        if not self._host:
            self.send(b"", "text/plain", 302, [("Location", f"http://{self.connection.getsockname()[0]}:{watch.port}/")])
        elif path in PAGES:
            file, kind = PAGES[path]
            self.send(file.read_bytes(), kind)
        elif path == "/api/hello":
            self.hello(watch.door, on=watch.on, app=watch.playing, hands=watch.hands.there, controllers=presence.controllers(), display=presence.display(), supply=self.supply_words(watch))
        elif path in ("/live.mp4", "/live.pcm") and self.command == "GET":
            if self._may(watch, dict(word.partition("=")[::2] for word in words.split("&"))):
                (self._show if path == "/live.mp4" else self._play)(watch)
        else:
            self.json({"error": "There is no such page"}, 404)

    do_HEAD = do_GET

    def do_POST(self):
        if not self._host or self.path not in self.sealed:
            self.json({"error": "Use the page"}, 403)
        else:
            super().do_POST()

    def change(self, watch, data):
        door = watch.door
        if self.path == "/api/code":
            self.json({"code": door.show(self.client_address[0])})
            return
        try:
            if self.path == "/api/enter":
                self.json(door.enter(data))
            elif self.path == "/api/return":
                self.json(door.back(data, watch.phones))
            else:
                session, message = door.open(data, known=True)
                words = message.get("with")
                self.json(door.answer(session, message["count"], watch.do(message.get("do"), words if isinstance(words, dict) else {}, session)))
        except ValueError as error:
            self.json({"error": str(error)}, 403)

    # -- the video and the sound --------------------------------------------------------------
    def _may(self, watch, words):
        if watch.on and (watch.admits(words.get("ticket", "")) or watch.phones.opens(words.get("key", ""))):
            return True
        self.json({"error": "Use the page" if watch.on else "That is turned off at the display"}, 403)
        return False

    def _show(self, watch):
        try:
            eye = watch.eye()
        except OSError as error:
            log.warning("the video cannot begin: %s", error)
            self.json({"error": "There is no video at the moment"}, 503)
            return
        with eye:
            try:
                facts = self._facts(eye)
            except (OSError, ValueError) as error:
                log.warning("the video cannot begin: %s", error)
                self.json({"error": "There is no video at the moment"}, 503)
                return
            try:
                with watch.looking():
                    self._pass_on(watch, eye, *facts)
            except OSError as error:        # the page is closed, or the network is gone
                log.debug("the video has ended: %s", error)

    def _play(self, watch):
        """The sound, two sides with 16 bits and 48,000 times a second. Nothing comes while it is quiet."""
        try:
            with watch.copy() as line:
                self._begin("application/octet-stream")
                rest = b""
                while watch.on and not watch.over:
                    ready, _, _ = select.select([line, self.connection], [], [], 1.0)
                    if self.connection in ready:    # the page says nothing any more, so this is its end
                        break
                    if line in ready:
                        piece = line.recv(CHUNK)
                        if not piece:
                            break
                        rest += piece
                        whole = len(rest) // FRAME * FRAME
                        if rest[:whole].strip(b"\0"):
                            self.connection.sendall(rest[:whole])
                        rest = rest[whole:]
        except OSError as error:
            log.debug("the sound has ended: %s", error)
        self.close_connection = True

    def _begin(self, kind):
        self.send_response(200)
        for name, value in ("Content-Type", kind), ("Cache-Control", "no-store"), ("X-Content-Type-Options", "nosniff"):
            self.send_header(name, value)
        self.end_headers()
        self.connection.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        self.connection.setsockopt(socket.SOL_SOCKET, socket.SO_SNDBUF, KEPT)

    @staticmethod
    def _facts(eye):
        """The line before the video, and what has come with it."""
        eye.settimeout(START)
        head = b""
        while b"\n" not in head:
            piece = eye.recv(CHUNK)
            if not piece or len(head) > CHUNK:
                raise ValueError("it says nothing")
            head += piece
        line, _, rest = head.partition(b"\n")
        return json.loads(line), rest

    def _pass_on(self, watch, eye, facts, rest):
        self._begin(f'video/mp4; codecs="{facts["codecs"]}"')
        self.connection.sendall(rest)       # maybe nothing yet
        while watch.on and not watch.over and (piece := eye.recv(CHUNK)):
            self.connection.sendall(piece)


def pressed(words):
    """(buttons, sticks, fingers on the picture) of what a page tells, or None if that makes no sense. Each may be missing: then it is None as well."""
    def places(what, names, least):
        return isinstance(what, dict) and all(names(name) and isinstance(place, list) and len(place) == 2 and all(type(part) in (int, float) and least <= part <= 1 for part in place) for name, place in what.items())

    down, sticks, fingers = words.get("down"), words.get("sticks", {}), words.get("fingers")
    if down is not None and not (isinstance(down, list) and all(isinstance(word, str) for word in down)) or not places(sticks, STICKS.__contains__, -1):
        return None
    if fingers is not None and not (places(fingers, re.compile(r"\d{1,12}").fullmatch, 0) and len(fingers) <= FINGERS):
        return None
    return down, sticks, fingers


class Watch:
    """Serves until ``close``."""

    def __init__(self, settings, door, *, phones=None, hands=None, sound=None, supply=None, copy=Copy, eye=EYE, port=PORT, host=""):
        self.sound, self.copy, self.supply = sound, copy, supply        # how loud it is, what gives a copy of it, and whether there is enough power
        self.settings, self.door, self.playing = settings, door, ""       # playing: the app that is on. The display then cannot show a code
        self.phones, self.hands, self._eye = Phones() if phones is None else phones, hands or Hands(), eye
        self.address, self._server, self.watching = (host, port), None, 0
        self._tickets, self._lock, self._over = {}, threading.Lock(), threading.Event()
        self._thread = threading.Thread(target=self._serve, daemon=True, name="watch")
        self._thread.start()

    def _serve(self):
        while not self._over.is_set():
            try:
                self._server = Server(self.address, Viewing)
            except OSError as error:
                log.warning("port %d is taken: %s", self.address[1], error)
                self._over.wait(RETRY)
                continue
            self._server.page = self
            with self._server:
                self._server.serve_forever(1.0)
            return

    @property
    def port(self):
        return self._server.server_port if self._server else self.address[1]

    @property
    def there(self):
        """Whether this Raspberry Pi can make a video at all."""
        return self.door is not None and self._eye.exists()

    @property
    def on(self):
        return self.there and self.settings.watch == "on"

    @property
    def over(self):
        return self._over.is_set()

    def ending(self):
        """What comes behind the address of this Raspberry Pi in a code for cameras. It lets a phone in without typing."""
        return f":{self.port}/#{self.door.invite()}"

    def eye(self):
        line = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        try:
            line.connect(str(self._eye))
        except OSError:
            line.close()
            raise
        return line

    def looking(self):
        """Counts who looks, for the display: people there want to know."""
        return _Count(self)

    # -- letting people in ------------------------------------------------------------------
    def _ticket(self):
        now, ticket = time.monotonic(), secrets.token_urlsafe(18)
        with self._lock:
            self._tickets = {one: until for one, until in self._tickets.items() if until > now}
            self._tickets[ticket] = now + TICKET
        return ticket

    def admits(self, ticket):
        with self._lock:
            return self._tickets.pop(ticket, 0) > time.monotonic()

    def do(self, what, words, session):
        """{"value"} or {"error"}."""
        if what == "forget":
            self.phones.forget(session.key)
            return {"value": True}
        if not self.on:
            return {"error": "Somebody has turned this off at the display."}
        if what == "look":
            return {"value": {"ticket": self._ticket(), "known": session.key in self.phones}}
        if what == "keep":
            name = words.get("name")
            self.phones.keep(session.key, "".join(c for c in name if c.isprintable())[:40] if isinstance(name, str) else "")
            return {"value": True}
        if what == "invite":        # somebody who is in lets another one in, also where there is no display
            self.door.show()
            return {"value": self.door.code}
        if what == "hold" and (found := pressed(words)) is not None:
            down, sticks, fingers = found
            good = True if down is None else self.hands.hold(session.key, down, sticks)
            return {"value": good if fingers is None else self.hands.touch(session.key, fingers) and good}
        if what == "loud" and self.sound is not None:
            return self._loud(words)
        if what == "link":
            return {"value": self.phones.link()}
        return {"error": "That is not possible."}

    def _loud(self, words):
        """How loud the Raspberry Pi is itself, after changing that if somebody wants to."""
        level = words.get("level")
        if type(level) is int and 0 <= level <= 100:
            self.sound.put(level)
        level, muted = self.sound.state
        return {"value": {"level": 0 if muted else level, "there": self.sound.there}}

    def close(self):
        self._over.set()
        if self._server:
            self._server.shutdown()
        self.hands.close()
        self._thread.join(5)


class _Count:
    def __init__(self, watch):
        self.watch = watch

    def __enter__(self):
        with self.watch._lock:
            self.watch.watching += 1

    def __exit__(self, *_):
        with self.watch._lock:
            self.watch.watching -= 1
