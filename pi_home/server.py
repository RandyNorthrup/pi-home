"""The page for phones: the same row of apps, to start one of them.

Whoever is in the Wi-Fi of the Raspberry Pi may choose. Four more pages change the
network, pair controllers, get apps from the Pi Store and make room on the card, for
people who can read the code on the TV (see seal.py). Everything else, such as turning it off, is only possible
at the Raspberry Pi itself. While an app is on, these pages are gone and the app has
the address for its own.
"""

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from io import BytesIO
import ipaddress
import json
import logging
from pathlib import Path
import re
from socketserver import TCPServer
import threading

from PIL import Image

from . import guard, network, nm, presence
from .bluetooth import Plain
from .connect import wrong_password
from .devices import WHAT
from .screen import cover
from .settings import OPTIONS
from .storing import about, missing
from .store import SELF, cover_file, farewell, kept, losses, places

log = logging.getLogger(__name__)

WEB, ASSETS = Path(__file__).resolve().parent / "web", Path(__file__).resolve().parent / "assets"
FILES = {     # apps have the same address later, and phones keep files: so the names have to be of this program only
    "/": (WEB / "index.html", "text/html; charset=utf-8"), "/home.css": (WEB / "home.css", "text/css; charset=utf-8"),
    "/home.js": (WEB / "home.js", "text/javascript; charset=utf-8"),
    "/network": (WEB / "network.html", "text/html; charset=utf-8"), "/network.js": (WEB / "network.js", "text/javascript; charset=utf-8"),
    "/bluetooth": (WEB / "bluetooth.html", "text/html; charset=utf-8"), "/bluetooth.js": (WEB / "bluetooth.js", "text/javascript; charset=utf-8"),
    "/store": (WEB / "store.html", "text/html; charset=utf-8"), "/store.js": (WEB / "store.js", "text/javascript; charset=utf-8"),
    "/storage": (WEB / "storage.html", "text/html; charset=utf-8"), "/storage.js": (WEB / "storage.js", "text/javascript; charset=utf-8"),
    "/sound": (WEB / "sound.html", "text/html; charset=utf-8"), "/sound.js": (WEB / "sound.js", "text/javascript; charset=utf-8"),
    "/weak.js": (WEB / "weak.js", "text/javascript; charset=utf-8"), "/door.js": (WEB / "door.js", "text/javascript; charset=utf-8"), "/nacl.js": (WEB / "nacl.js", "text/javascript; charset=utf-8"),
    "/home-medium.ttf": (ASSETS / "MPLUS1p-Medium.ttf", "font/ttf"), "/home-bold.ttf": (ASSETS / "MPLUS1p-Bold.ttf", "font/ttf"),
}
HEADERS = ("X-Content-Type-Options", "nosniff"), ("X-Frame-Options", "DENY"), ("Referrer-Policy", "no-referrer")
# Addresses that phones and computers open to find out whether a network has a page of its own.
PROBES = {
    "/generate_204", "/gen_204", "/hotspot-detect.html", "/library/test/success.html", "/connecttest.txt", "/ncsi.txt",
    "/canonical.html", "/success.txt", "/redirect", "/fwlink",
}
APPLE = {"/hotspot-detect.html", "/library/test/success.html"}
SUCCESS = b"<HTML><HEAD><TITLE>Success</TITLE></HEAD><BODY>Success</BODY></HTML>"
NEARBY = tuple(map(ipaddress.IPv4Network, ("127.0.0.0/8", "10.0.0.0/8", "169.254.0.0/16", "192.168.0.0/16", "172.16.0.0/12")))      # addresses that only exist in networks of people
LARGEST = 3000          # bytes of a question. The marks of all files that the page about the storage shows have to go into one
MARKS = re.compile(r"([\w-]{8}){1,200}", re.ASCII)
NEAR = "devices", "pair", "connect", "disconnect", "unpair", "answer", "cancel", "test"     # what the page about Bluetooth asks for
MOST = 40               # Wi-Fis or devices in a list
RETRY = 3.0             # seconds until the port is tried again


def is_own(host):
    """Whether a Raspberry Pi in the same network can be called like this. Anybody can send any text here, so it is not for a regular expression."""
    name, _, end = host.partition(".")
    if end in ("", "local"):
        return host in ("localhost", "raspberrypi") or end == "local" and name.isascii() and name.replace("-", "").replace("_", "").isalnum()
    try:
        address = ipaddress.IPv4Address(host)
    except ValueError:
        return False
    return any(address in network for network in NEARBY)


class Handler(guard.Patient, BaseHTTPRequestHandler):
    largest = LARGEST
    policy = "default-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'"      # what a browser lets the page do
    sealed = "/api/code", "/api/enter", "/api/do"
    protocol_version, timeout = "HTTP/1.0", 20  # a new connection for each request, so that none leads here once an app is on

    def log_message(self, *_):
        pass

    def send(self, content, kind, code=200, headers=()):
        self.send_response(code)
        for name, value in (("Content-Type", kind), ("Content-Length", str(len(content))), ("Cache-Control", "no-store"), ("Content-Security-Policy", self.policy), *HEADERS, *headers):
            self.send_header(name, value)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(content)

    def json(self, value, code=200):
        self.send(json.dumps(value).encode(), "application/json; charset=utf-8", code)

    @property
    def _host(self):
        """How somebody has called this Raspberry Pi. "" if that is no name of it: then another website may be behind it."""
        host = self.headers.get("Host", "").rsplit(":", 1)[0].lower()
        return host if is_own(host) else ""

    def do_GET(self):
        page, path = self.server.page, self.path.split("?")[0]
        host = self.headers.get("Host", "").rsplit(":", 1)[0].lower()
        if not is_own(host) or path in PROBES:
            # An iPhone stays in the Wi-Fi once it gets the expected answer.
            if path in APPLE and self.client_address[0] in page.seen:
                self.send(SUCCESS, "text/html")
            else:
                self.send(b"", "text/plain", 302, [("Location", f"http://{network.address(page.net.now, self.connection.getsockname()[0])}/")])
        elif path == "/" and page.watch is not None and page.watch.on and "apps" not in self.path.partition("?")[2]:       # the picture with its controls. The list of apps is one step behind it
            page.seen.add(self.client_address[0])
            self.send(b"", "text/plain", 302, [("Location", f"http://{host}:{page.watch.port}/")])
        elif path in FILES:
            page.seen.add(self.client_address[0])
            file, kind = FILES[path]
            self.send(file.read_bytes(), kind)
        elif path == "/api/apps":
            self.json({"apps": [{"id": app.id, "name": app.name, "about": app.about} for app in page.apps], "starting": page.starting, "network": page.can_change, "bluetooth": page.can_pair, "store": page.can_shop, "files": page.desk is not None, "watch": page.watch is not None and page.watch.on, "display": presence.display(), "storage": page.can_clean, "sound": page.can_hear, "room": page.storage.now.line if page.storage is not None else "", "supply": page.short_of_power})
        elif path == "/files" and page.desk is not None:
            self.send(b"", "text/plain", 302, [("Location", f"http://{host}:{page.desk.port}/")])   # it has a server of its own, which stays while an app is on
        elif path == "/watch" and page.watch is not None:
            self.send(b"", "text/plain", 302, [("Location", f"http://{host}:{page.watch.port}/")])
        elif path == "/api/hello" and page.has_door:
            self.hello(page.door)
        elif match := re.fullmatch(r"/cover/(\d{1,3})\.jpg", path):
            picture = page.cover(int(match[1]))
            self.send(picture, "image/jpeg") if picture else self.json({"error": "There is no such picture"}, 404)
        elif match := re.fullmatch(r"/store/([a-z0-9-]{1,64})\.jpg", path):
            picture = page.offered(match[1])
            self.send(picture, "image/jpeg") if picture else self.json({"error": "There is no such picture"}, 404)
        else:
            self.json({"error": "There is no such page"}, 404)

    do_HEAD = do_GET

    def do_POST(self):
        length = self.headers.get("Content-Length", "0")
        if not length.isdecimal() or int(length) > self.largest:
            self.close_connection = True
            self.json({"error": "Too much"}, 413)
            return
        self.expect(int(length))
        body = self.rfile.read(int(length))
        # Another website cannot send this header without asking first, and nobody answers that.
        if self.headers.get("X-Pi-Home") != "1":
            self.json({"error": "Use the page"}, 403)
            return
        try:
            data = json.loads(body)
        except ValueError:
            data = None
        data = data if isinstance(data, dict) else {}
        if self.path in self.sealed:
            self.change(self.server.page, data)
        elif self.path == "/api/start" and self.server.page.start(data.get("id")):
            self.json({"ok": True})
        elif self.path == "/api/clock" and type(data.get("now")) is int and 1.7e12 < data["now"] < 9e12:
            network.set_clock(data["now"])
            self.json({"ok": True})
        else:
            self.json({"error": "That is not possible"}, 400)


    def hello(self, door, **more):
        """What a page has to know before it can come in."""
        self.json({"key": door.public, "shown": door.visible, "free": door.free(self.client_address[0]), **more})

    def change(self, page, data):
        """What the pages about the network, Bluetooth, the store and the storage ask for."""
        if not page.has_door:
            self.json({"error": "That is not possible here"}, 404)
        elif self.path == "/api/code":
            self.json({"code": page.door.show(self.client_address[0])})
        else:
            try:
                if self.path == "/api/enter":
                    self.json(page.door.enter(data))
                    return
                session, message = page.door.open(data)
            except ValueError as error:
                self.json({"error": str(error)}, 403)
                return
            words = message.get("with")
            self.json(page.door.answer(session, message["count"], page.do(message.get("do"), words if isinstance(words, dict) else {}, self.client_address[0])))


class Server(guard.Calm, ThreadingHTTPServer):
    daemon_threads, block_on_close, request_queue_size = True, False, 64

    def server_bind(self):
        """The one of HTTPServer also asks the network for the name of this computer. Nobody needs it, and without a network that takes seconds."""
        TCPServer.server_bind(self)
        self.server_name, self.server_port = self.server_address[:2]

    def handle_error(self, _request, client):
        log.debug("a request of %s went wrong", client, exc_info=True)


def _is_name(ssid):
    try:
        return isinstance(ssid, str) and 0 < len(ssid.encode("utf-8", "surrogateescape")) <= 32
    except UnicodeError:
        return False


class Page:
    """Serves until ``close``. ``want`` is called with the app that somebody has chosen."""

    seen = set()        # addresses that have opened the page

    def __init__(self, apps, want, port, host="", *, net=None, radio=None, door=None, store=None, desk=None, watch=None, sound=None, storage=None, supply=None):
        self.apps, self.want, self.starting = apps, want, ""
        self.net, self.radio, self.door, self.store = net or network.Plain(), radio or Plain(), door, store     # radio: Bluetooth
        self.desk, self.watch, self.sound, self.storage, self.supply = desk, watch, sound, storage, supply      # the pages for files and for the display have servers of their own
        self.address, self._server, self._covers = (host, port), None, {}
        self._over, self._lock = threading.Event(), threading.Lock()
        self._thread = threading.Thread(target=self._serve, daemon=True, name="page")
        self._thread.start()

    def _serve(self):
        while not self._over.is_set():
            try:
                self._server = Server(self.address, Handler)
            except OSError as error:
                log.warning("port %d is taken: %s", self.address[1], error)
                self._over.wait(RETRY)
                continue
            self._server.page = self
            with self._server:
                self._server.serve_forever(0.1)
            return

    @property
    def port(self):
        return self._server.server_port if self._server else 0

    def renew(self, apps):
        """An app has come, gone or changed."""
        with self._lock:
            self.apps, self._covers = apps, {}

    def start(self, number):
        app = next((app for app in self.apps if app.id == number), None)
        if app is not None and self.store is not None and self.store.holds(app.id):
            return False
        if app is not None and not self.starting:
            self.starting = app.name
            self.want(app)
        return app is not None

    @property
    def short_of_power(self):
        """What helps, sentence by sentence, or nothing if there is enough."""
        return self.supply.help() if self.supply is not None and self.supply.is_news else []

    # -- for pages that know the code ------------------------------------------------------
    @property
    def can_change(self):
        """The network."""
        return self.door is not None and self.net.now.ready

    @property
    def can_pair(self):
        return self.door is not None and self.radio.now.there

    @property
    def can_shop(self):
        return self.door is not None and self.store is not None

    @property
    def can_clean(self):
        return self.door is not None and self.storage is not None

    @property
    def can_hear(self):
        return self.door is not None and self.sound is not None and self.sound.there

    @property
    def has_door(self):
        return self.can_change or self.can_pair or self.can_shop or self.can_clean or self.can_hear

    def do(self, what, words, client):
        """{"value"} or {"error"}."""
        if what in ("shop", "check", "get", "remove"):
            return self._shop(what, words) if self.can_shop else {"error": "That is not possible here."}
        if what in ("storage", "clean", "clear", "drop", "erase"):
            return self._storage(what, words) if self.can_clean else {"error": "That is not possible here."}
        if what == "sound":
            return {"value": self.sound.page(words)} if self.can_hear else {"error": "There is no sound at the moment."}
        if what in NEAR:
            return self._near(what, words) if self.can_pair else {"error": "There is no Bluetooth at the moment."}
        return self._network(what, words, client) if self.can_change else {"error": "That is not possible here."}

    def _shop(self, what, words):
        now, number, numbers = self.store.now, words.get("id"), words.get("ids")
        if what == "get" and isinstance(numbers, list) and numbers and all(isinstance(one, str) and now.offer(one) for one in numbers):
            self.store.get(*sorted(set(numbers), key=lambda one: one == SELF))  # itself last, because it starts again afterwards
        elif what == "remove" and isinstance(number, str) and number in now.mine and number != SELF:
            self.store.remove(number, data=words.get("data") is True, packages=words.get("packages") is True)
        elif what in ("shop", "check"):
            self.store.look(now=what == "check")
            if isinstance(number, str) and number in now.mine and words.get("going") is True:
                self.store.weigh(number, going=True)
            elif isinstance(number, str) and now.offer(number):
                self.store.weigh(number)
        else:
            return {"error": "That is not possible."}
        now = self.store.now
        return {"value": {"doing": now.doing, "share": now.share, "last": now.last, "good": now.good, "looking": now.looking, "lacking": now.lacking, "apps": self._shelf(now)}}

    def _shelf(self, now):
        """Everything in the store, and what is here without being there."""
        offers = {offer.id: offer for offer in now.offers}
        found = []
        for number in dict.fromkeys((*offers, *now.mine)):
            offer, mine = offers.get(number), now.mine.get(number)
            state = "busy" if number in now.waiting else "get" if mine is None else "update" if number in now.updates else "own" if mine.kind == "own" else "installed"
            facts = {"about": offer.about, "more": offer.more, "needs": offer.needs, "size": offer.size, "version": offer.version} if offer else {}
            if number in now.costs and state in ("get", "update"):
                cost = now.costs[number]
                facts.update(cost=cost.shortage(offer.name) if cost.lacking else cost.words(), lacking=cost.lacking)
            if mine is not None:
                thing = self.storage.now.thing("app", number) if self.storage is not None else None       # what is not known yet comes later
                facts.update(here=mine.version or (offer.version if offer and offer.commit == mine.commit else ""), data=thing.data + thing.cache if thing else 0, places=places(kept(mine.data)), losses=losses(now, number), goes=farewell(now.goes.get(number)))
            found.append({"id": number, "name": (offer or mine).name, "offered": offer is not None, "mine": mine is not None, "home": number == SELF, "state": state, **facts})
        return found

    def _storage(self, what, words):
        """What takes the room, and one folder if the page shows one."""
        path, number, marks = words.get("path"), words.get("id"), words.get("marks")
        path = path if isinstance(path, str) and len(path) < 1000 else None
        if what == "clean":
            self.storage.clean()
        elif what == "clear" and isinstance(number, str) and self.storage.now.thing("app", number):
            self.storage.clear(number)
        elif what == "drop" and isinstance(number, str) and path is not None and any(one.path == path for one in getattr(self.storage.now.thing("app", number), "costly", ())):
            self.storage.drop(number, path)
            path = None
        elif what == "erase" and path is not None and isinstance(marks, str) and MARKS.fullmatch(marks):
            self.storage.erase(path, [marks[at:at + 8] for at in range(0, len(marks), 8)])
        elif what != "storage":
            return {"error": "That is not possible."}
        if words.get("new") is True:
            self.storage.forget_note()
        self.storage.look()
        self.storage.seen()
        if path is not None and (words.get("new") is True or path not in self.storage.now.listings):
            self.storage.open(path)
        now = self.storage.now
        listing = now.listings.get(path) if path is not None else None
        return {"value": {
            "total": now.total, "free": now.free, "parts": now.parts, "known": now.known, "busy": now.busy, "note": now.note, "good": now.good, "other": now.other,
            "spare": now.spare, "missing": missing(now), "waste": [{"words": about(waste), "size": waste.size, "can": now.helper or not waste.root} for waste in now.waste],
            "things": [{"kind": thing.kind, "id": thing.id, "name": thing.name, "size": thing.size + thing.cache, "files": thing.files, "code": thing.code, "data": thing.data, "cache": thing.cache, "costly": [{"path": one.path, "title": one.title, "loss": one.loss, "size": one.size} for one in thing.costly]} for thing in now.things],
            "shop": self.can_shop,
            "folder": {"path": path, "looking": listing.looking, "gone": listing.gone, "size": listing.size, "more": listing.count - len(listing.items),
                       "items": [{"name": item.name, "label": item.label, "size": item.size, "files": item.files, "folder": item.folder, "mark": item.mark} for item in listing.items]} if listing is not None else None,
        }}

    def offered(self, number):
        """The picture of an app in the store."""
        offer = self.store.now.offer(number) if self.store is not None else None
        try:
            return cover_file(offer).read_bytes() if offer else b""
        except OSError:
            return b""

    def _near(self, what, words):
        """Bluetooth. Only a page that is open asks again and again with ``find``. So the search ends by itself a moment after the page is gone."""
        radio, now = self.radio, self.radio.now
        if what in ("pair", "connect", "disconnect", "unpair"):
            device = next((device for device in now.devices if device.address == words.get("id")), None)
            if now.busy:
                return {"error": "Only one thing at a time. Please wait a moment."}
            if device is None or device.paired == (what == "pair"):
                return {"error": "That is not possible any more."}
            {"pair": radio.pair, "connect": radio.connect, "disconnect": radio.disconnect, "unpair": radio.forget}[what](device.address)
        elif what == "answer":
            if not now.question or words.get("code") != now.question:   # the answer to a question before this one
                return {"error": "It does not ask for that any more."}
            radio.answer(words.get("yes") is True)
        elif what == "cancel":
            radio.cancel()
        elif what == "test":
            device = next((device for device in now.devices if device.address == words.get("id") and device.connected and device.kind == "sound"), None)
            if device is None or self.sound is None:
                return {"error": "That is not possible any more."}
            self.sound.test(self.sound.near().get(device.address, ""))
        if words.get("seek") is True:       # although sound goes to headphones
            radio.seek()
        if words.get("find") is True or self.radio.now.busy.startswith("Pairing"):  # BlueZ may want to know something, and somebody has to be there for that
            radio.look()
        now = self.radio.now
        return {"value": {
            "busy": now.busy, "note": now.note, "good": now.good, "question": now.question, "typing": now.typing, "quiet": now.quiet,
            "devices": [{"id": device.address, "name": device.name, "kind": WHAT[device.kind], "paired": device.paired, "connected": device.connected, "battery": device.battery, "other": device.other}
                        for device in now.devices[:MOST]],
        }}

    def _network(self, what, words, client):
        ssid = words.get("ssid")
        if what == "look":
            self.net.look(pause=words.get("pause") is True)
        elif what == "join" and _is_name(ssid) and isinstance(words.get("password", ""), str):
            password = words.get("password", "")
            wrong = wrong_password(password) if password else ""
            if wrong:
                return {"error": wrong}
            self.net.join(ssid, password, hidden=words.get("hidden") is True)
        elif what == "forget" and _is_name(ssid):
            self.net.forget(ssid)
        elif what == "hotspot" and words.get("how") in OPTIONS["hotspot"]:
            self.net.choose(words["how"])
        elif what != "state":
            return {"error": "That is not possible."}
        return {"value": self._state(client)}

    def _state(self, client):
        now = self.net.now
        return {
            "busy": now.busy, "note": now.note, "good": now.good, "limit": now.limit, "radios": now.radios, "canLook": now.can_look,
            "cable": now.cable, "cableAddress": now.cable_address, "wifi": now.wifi, "wifiAddress": now.wifi_address,
            "hotspot": now.hotspot, "guests": now.guests, "name": nm.readable(now.ssid), "how": self.net.settings.hotspot,
            "here": "hotspot" if client.rpartition(".")[0] == now.portal.rpartition(".")[0] else "network",
            "places": [{"ssid": place.ssid, "name": nm.readable(place.ssid), "signal": place.signal, "lock": place.lock, "saved": nm.readable(place.ssid) in now.known,
                        "joined": nm.readable(place.ssid) == now.wifi} for place in now.places[:MOST]],
        }

    def cover(self, number):
        with self._lock:
            if number >= len(self.apps):
                return b""
            if number not in self._covers:
                out = BytesIO()
                Image.fromarray(cover(self.apps[number])).save(out, "JPEG", quality=85)
                self._covers[number] = out.getvalue()
            return self._covers[number]

    def close(self):
        self._over.set()
        if self._server:
            self._server.shutdown()
        self._thread.join(5)
