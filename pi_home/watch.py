"""The page that shows the display of the Raspberry Pi, for when there is none, or for somebody who is not in front of it.

It has a server of its own at port 8082, and that one stays when an app gets the display
and port 8080. The video comes from a small service of the system that does nothing else
(see pi_home_eye). Pi Home only lets people in and hands the video on, as it comes.

The sound comes separately, as it is, because that costs less than packing it (see sound.py).

Whoever wants to look needs the code from the display once, or somebody who lets them in
(see asking.py). A phone may then be remembered (see phones.py). The page can also press the
buttons of a controller, touch the picture and type (hands.py). What the page asks for is
sealed like on the other pages. The video itself is not.

A line that stays open tells each page at once what changes: which app is on, which buttons
it needs (see controls.py), and whether somebody has a real controller, keyboard or mouse,
because then nobody needs any on the glass.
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

from . import letters, presence
from .asking import Asking
from .controls import HOME
from .guard import HEAD_MOST, HEAD_TIME
from .hands import BUTTONS, FINGERS, STICKS, Hands
from .phones import Phones
from .server import APPLE, ASSETS, SUCCESS, WEB, Handler, Page, Server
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
IDLE = 75.0             # seconds until a connection that nobody uses is closed. The page says something at least every 20 seconds, and a new connection for each press would take longer than the press
GLANCE = 0.2            # seconds between two looks at what is plugged in
DISPLAY = 2.0           # the same for the display
ALIVE = 10.0            # seconds after which a page hears something, even if there is no news. Otherwise nobody would notice that it is gone
REMOTE = 300.0          # seconds for which the remote control of the TV counts as something in a hand. Nobody can tell when it is put away
AROUND = 30.0           # seconds after its last word for which a phone counts as one that can show a code
TEXT = 400              # letters at once
HELD = 12               # keys at once
PAGES = {
    "/": (WEB / "watch.html", "text/html; charset=utf-8"), "/watch.js": (WEB / "watch.js", "text/javascript; charset=utf-8"), "/hear.js": (WEB / "hear.js", "text/javascript; charset=utf-8"), "/pad.js": (WEB / "pad.js", "text/javascript; charset=utf-8"), "/weak.js": (WEB / "weak.js", "text/javascript; charset=utf-8"), "/watch.css": (WEB / "watch.css", "text/css; charset=utf-8"),
    "/home.css": (WEB / "home.css", "text/css; charset=utf-8"), "/door.js": (WEB / "door.js", "text/javascript; charset=utf-8"), "/nacl.js": (WEB / "nacl.js", "text/javascript; charset=utf-8"),
    "/home-medium.ttf": (ASSETS / "MPLUS1p-Medium.ttf", "font/ttf"), "/home-bold.ttf": (ASSETS / "MPLUS1p-Bold.ttf", "font/ttf"),
}


class Viewing(Handler):
    policy = Handler.policy + "; media-src blob: data:"     # that is how a page gives a video to the player. The second one keeps a phone awake
    sealed = *Handler.sealed, "/api/return", "/api/ask"
    protocol_version, timeout = "HTTP/1.1", IDLE            # unlike port 8080, this one stays while an app is on, so its connections may do so too

    def handle_one_request(self):
        """Between two requests a page may be quiet for longer than within one."""
        if not select.select([self.connection], [], [], IDLE)[0]:
            self.close_connection = True
            return
        self.line.expect(HEAD_MOST, HEAD_TIME)
        super().handle_one_request()

    def do_GET(self):
        watch, (path, _, words) = self.server.page, self.path.partition("?")
        if not self._host:
            self.send(b"", "text/plain", 302, [("Location", f"http://{self.connection.getsockname()[0]}:{watch.port}/")])
        elif path in PAGES:
            file, kind = PAGES[path]
            self.send(file.read_bytes(), kind)
        elif path == "/api/hello":
            self.hello(watch.door, others=watch.others, **watch.news())
        elif path == "/api/news" and self.command == "GET":
            self._tell(watch)
        elif path in ("/live.mp4", "/live.pcm") and self.command == "GET":
            if self._may(watch, dict(word.partition("=")[::2] for word in words.split("&"))):
                self.close_connection = True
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
            elif self.path == "/api/ask":
                self.json(watch.ask(data, self.client_address[0]))
            elif self.path == "/api/return":
                self.json(door.back(data, watch.phones))
            else:
                session, message = door.open(data, known=True)
                words = message.get("with")
                self.json(door.answer(session, message["count"], watch.do(message.get("do"), words if isinstance(words, dict) else {}, session)))
        except ValueError as error:
            self.json({"error": str(error)}, 403)

    def _tell(self, watch):
        """What is new, as long as the page is open. It is nothing that needs a code."""
        said, at = None, 0.0
        try:
            self._begin("text/event-stream")
            while not watch.over:
                now = watch.news()
                if now != said or time.monotonic() - at > ALIVE:
                    self.connection.sendall(f"data: {json.dumps(now)}\n\n".encode() if now != said else b":\n\n")
                    said, at = now, time.monotonic()
                if select.select([self.connection], [], [], GLANCE)[0]:     # the page says nothing any more, so this is its end
                    break
        except OSError as error:
            log.debug("a page is closed: %s", error)
        self.close_connection = True

    # -- the video and the sound --------------------------------------------------------------
    def _may(self, watch, words):
        self.who, self.since = watch.admits(words.get("ticket", "")), time.monotonic()
        if self.who is None:
            self.who = watch.phones.opens(words.get("key", ""))
        if watch.on and self.who is not None:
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
                while self._goes_on(watch):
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

    def _goes_on(self, watch):
        return watch.on and not watch.over and not watch.asking.is_out(self.who, self.since)

    def _begin(self, kind):
        """An answer without an end."""
        self.close_connection = True
        self.send_response(200)
        for name, value in ("Content-Type", kind), ("Cache-Control", "no-store"), ("X-Content-Type-Options", "nosniff"), ("Connection", "close"):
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
        while self._goes_on(watch) and (piece := eye.recv(CHUNK)):
            self.connection.sendall(piece)


class Leading(Handler):
    """While an app without a page of its own is on, its address leads here."""

    def do_GET(self):
        watch, path = self.server.page, self.path.split("?")[0]
        if path in APPLE and self.client_address[0] in Page.seen:       # an iPhone stays in the Wi-Fi once it gets the expected answer
            self.send(SUCCESS, "text/html")
        elif path.startswith("/api/"):
            self.json({"error": "There is no such page"}, 404)          # the list of apps then opens this address anew
        else:
            Page.seen.add(self.client_address[0])
            self.send(b"", "text/plain", 302, [("Location", f"http://{self._host or self.connection.getsockname()[0]}:{watch.port}/")])

    do_HEAD = do_GET

    def do_POST(self):
        self.close_connection = True
        self.json({"error": "There is no such page"}, 404)


class Sign:
    """Has the port of the pages while an app is on that does not need it."""

    def __init__(self, watch, port, host=""):
        self._server = None
        try:
            self._server = Server((host, port), Leading)
        except OSError as error:        # the app has it after all
            log.info("port %d is taken: %s", port, error)
            return
        self._server.page = watch
        threading.Thread(target=self._server.serve_forever, args=(0.1,), daemon=True, name="sign").start()

    @property
    def port(self):
        return self._server.server_port if self._server else 0

    def close(self):
        """The port is free afterwards."""
        if self._server:
            self._server.shutdown()
            self._server.server_close()
            self._server = None


def _is_place(place, least):
    return isinstance(place, list) and len(place) == 2 and all(type(part) in (int, float) and least <= part <= 1 for part in place)


def _are_places(what, names, least):
    return isinstance(what, dict) and all(names(name) and _is_place(place, least) for name, place in what.items())


def _are_words(what, most=99):
    return isinstance(what, list) and len(what) <= most and all(isinstance(word, str) for word in what)


def pressed(words):
    """(buttons, sticks, fingers on the picture, keys, mouse) of what a page tells, or None if that makes no sense. Each may be missing: then it is None as well."""
    down, sticks, fingers, keys, mouse = words.get("down"), words.get("sticks", {}), words.get("fingers"), words.get("keys"), words.get("mouse")
    if down is not None and not _are_words(down) or not _are_places(sticks, STICKS.__contains__, -1) or keys is not None and not _are_words(keys, HELD):
        return None
    if fingers is not None and not (_are_places(fingers, re.compile(r"\d{1,12}").fullmatch, 0) and len(fingers) <= FINGERS):
        return None
    if mouse is not None and not (isinstance(mouse, dict) and _is_place(mouse.get("at"), 0) and _are_words(mouse.get("down", []), len(BUTTONS)) and type(mouse.get("wheel", 0)) is int and abs(mouse.get("wheel", 0)) <= 20):
        return None
    return down, sticks, fingers, keys, mouse


class Around:
    """What the page needs from the rest of the program. This one stands for a Raspberry Pi where nothing is on."""

    def is_loading(self):
        """Whether the app that is on cannot hear a press yet."""
        return False

    def controls(self):
        """The buttons for what is on the display (see controls.py)."""
        return HOME

    def has_page(self):
        """Whether the app that is on has a page of its own."""
        return False

    def colors(self):
        """Those of the app that is on, or None (see apps.py)."""
        return None

    def remote_at(self):
        """When somebody has last used the remote control of the TV."""
        return float("-inf")

    def hotspot(self):
        """The name of the Wi-Fi that the Raspberry Pi makes, "" while it makes none, or None if it never does."""
        return ""

    def go_home(self):
        """End the app. Whether there is one."""
        return False

    def write(self, text):
        """Takes a text for the home screen. Whether it wants one."""
        return False


class Watch:
    """Serves until ``close``."""

    def __init__(self, settings, door, *, phones=None, hands=None, sound=None, supply=None, copy=Copy, eye=EYE, port=PORT, host="", around=None):
        self.sound, self.copy, self.supply = sound, copy, supply        # how loud it is, what gives a copy of it, and whether there is enough power
        self.settings, self.door, self.playing = settings, door, ""       # playing: the app that is on. The display then cannot show a code
        self.phones, self.hands, self._eye = Phones() if phones is None else phones, hands or Hands(), eye
        self.address, self._server, self.watching = (host, port), None, 0
        self.around, self.asking = around or Around(), Asking()
        self._screen, self._heard = (True, float("-inf")), {}      # (whether there is a display, when that was). heard: when each phone has said something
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

    # -- what every page hears --------------------------------------------------------------
    @property
    def display(self):
        there, since = self._screen
        if time.monotonic() - since > DISPLAY:
            there = presence.display()
            self._screen = there, time.monotonic()
        return there

    def news(self):
        """How things are. It says nothing that nobody may know without the code."""
        real = set(presence.inputs())
        if time.monotonic() - self.around.remote_at() < REMOTE:
            real.add("remote")
        return {
            "on": self.on, "app": self.playing, "page": self.around.has_page(), "hands": self.hands.there, "display": self.display, "real": sorted(real),
            "controls": self.around.controls(), "loading": self.around.is_loading(), "colors": self.around.colors(), "asking": self.door is not None and self.door.visible, "came": self.asking.came, "hotspot": self.around.hotspot(),
            "supply": self.supply.help() if self.supply is not None and self.supply.is_news else [],
        }

    @property
    def others(self):
        """Whether a phone is in that can show the code to somebody."""
        now = time.monotonic()
        return any(now - when < AROUND for when in tuple(self._heard.values()))

    # -- letting people in ------------------------------------------------------------------
    def ask(self, data, address):
        """A phone wants to come in, and asks again and again. The display and the phones that are in show a code, and a controller can say yes."""
        key, again = data.get("key"), data.get("again") is True
        if not isinstance(key, str) or not re.fullmatch(r"[A-Za-z0-9+/]{43}=", key):
            raise ValueError("not a message")
        if self.door.free(address):
            return {"code": self.door.show(address)}
        if again or not data.get("shown"):
            self.door.show()
        left = self.asking.ask(key, again=again)
        if left == "yes":
            self.door.hide()        # the code was for this one
            return self.door.admit(key)
        return {"left": left, "alone": self.asking.waiting < 2, "others": self.others}

    def _ticket(self, key):
        now, ticket = time.monotonic(), secrets.token_urlsafe(18)
        with self._lock:
            self._tickets = {one: (until, who) for one, (until, who) in self._tickets.items() if until > now}
            self._tickets[ticket] = now + TICKET, key
        return ticket

    def admits(self, ticket):
        """Whose ticket that is, or None if it is not good."""
        with self._lock:
            until, key = self._tickets.pop(ticket, (0, None))
        return key if until > time.monotonic() else None

    def do(self, what, words, session):
        """{"value"} or {"error"}."""
        key = session.key
        if what == "forget":
            self.phones.forget(key)
            self._heard.pop(key, None)
            return {"value": True}
        if not self.on:
            return {"error": "Somebody has turned this off at the display."}
        if key not in self._heard and key not in self.phones:
            self.asking.welcome(key, _name(words))
        self._heard[key] = time.monotonic()
        if what == "look":
            return {"value": {"ticket": self._ticket(key), "known": key in self.phones}}
        if what == "keep":
            self.phones.keep(key, _name(words))
            return {"value": True}
        if what == "invite":        # somebody who is in lets another one in, also where there is no display
            self.door.show()
            return {"value": self.door.code}
        if what == "code":          # somebody asks for it. This phone shows it as well
            return {"value": self.door.code if self.door.visible else ""}
        if what == "new":
            return {"value": [{"id": number, "name": name} for number, name in self.asking.news(key)]}
        if what == "out" and type(words.get("id")) is int:
            return self._put_out(key, words["id"])
        if what == "hold" and (found := pressed(words)) is not None:
            return self._hold(key, *found)
        if what == "write" and isinstance(words.get("text"), str) and len(words["text"]) <= TEXT:
            return {"value": {"good": self.around.write(words["text"]) or self.hands.write(words["text"]), "lost": letters.lost(words["text"])}}
        if what == "home":
            return {"value": self.around.go_home()}
        if what == "loud" and self.sound is not None:
            return self._loud(words)
        if what == "link":
            return {"value": self.phones.link(key)}
        return {"error": "That is not possible."}

    def _put_out(self, key, number):
        bad = self.asking.put_out(key, number)
        if bad is None:
            return {"error": "That is not possible any more."}
        self.phones.forget(bad)
        self.door.drop(bad)
        self.hands.drop(bad)
        self._heard.pop(bad, None)
        return {"value": True}

    def _hold(self, key, down, sticks, fingers, keys, mouse):
        """What this page holds. The answer is the number of its controller, or false if there are enough without it."""
        good = True
        if down is not None:
            good = self.hands.hold(key, down, sticks) and (self.hands.player(key) or True)
        elif self.hands.player(key) and "controller" in presence.inputs():
            self.hands.drop(key)        # somebody has a real one now. For a game, this one would still be the first player
        for told, does in ((fingers, lambda: self.hands.touch(key, fingers)), (keys, lambda: self.hands.keys(key, keys)),
                           (mouse, lambda: self.hands.point(*mouse["at"], mouse.get("down", []), mouse.get("wheel", 0)))):
            if told is not None:
                good = does() and good
        lost = letters.lost("".join(name for name in keys or () if len(name) == 1))
        return {"value": {"good": good, "lost": lost} if lost else good}

    def _loud(self, words):
        """How loud the Raspberry Pi is itself and where its sound comes out, after changing that if somebody wants to. The page for it is not there while an app is on."""
        return {"value": self.sound.page({name: words[name] for name in ("level", "output") if name in words})}

    def close(self):
        self._over.set()
        if self._server:
            self._server.shutdown()
        self.hands.close()
        self._thread.join(5)


def _name(words):
    """What a phone calls itself."""
    name = words.get("name")
    return "".join(letter for letter in name if letter.isprintable())[:40] if isinstance(name, str) else ""


class _Count:
    def __init__(self, watch):
        self.watch = watch

    def __enter__(self):
        with self.watch._lock:
            self.watch.watching += 1

    def __exit__(self, *_):
        with self.watch._lock:
            self.watch.watching -= 1
