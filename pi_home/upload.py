"""The page that fills the folder with films, music, pictures and games.

It has a server of its own at port 8081, and that one stays when an app gets the
display and port 8080. So a film of 4 GB goes on arriving while somebody plays, and an
app that has nothing to show yet can say where people bring it something.

Everything that this page asks for is sealed like on the pages about the network and
the store (see seal.py), and needs the code from the display. Only the content of a
file comes as it is, because sealing gigabytes would take a phone too long. In front of
each piece is a sealed note that says where it belongs and what its checksum is, and
each note is good for once.

Getting a file from here is the business of giving.py. A browser never shows one as a page.
"""

import logging
import re
import socket
import threading

from . import share as shares
from .files import Refused
from .giving import Giving, hang_up
from .pace import step_back
from .server import ASSETS, WEB, Handler, Server

log = logging.getLogger(__name__)

PORT = 8081
PIECE = 8 * 1024 * 1024                 # bytes that a page sends at once
PIECE_MOST = 2 * PIECE
AT_ONCE = 4                             # pieces that are written at the same time
RETRY = 3.0                             # seconds until the port is tried again
WAKE = 1.0                              # seconds after which it looks whether it has to end
PAGES = {
    "/": (WEB / "files.html", "text/html; charset=utf-8"), "/files.js": (WEB / "files.js", "text/javascript; charset=utf-8"), "/files.css": (WEB / "files.css", "text/css; charset=utf-8"),
    "/home.css": (WEB / "home.css", "text/css; charset=utf-8"), "/door.js": (WEB / "door.js", "text/javascript; charset=utf-8"), "/nacl.js": (WEB / "nacl.js", "text/javascript; charset=utf-8"),
    "/home-medium.ttf": (ASSETS / "MPLUS1p-Medium.ttf", "font/ttf"), "/home-bold.ttf": (ASSETS / "MPLUS1p-Bold.ttf", "font/ttf"),
}


class Clerk(Handler):
    largest = 60_000                    # of a question. It can have the names of many files in it

    def do_GET(self):
        desk, path = self.server.page, self.path.split("?")[0]
        if not self._host:
            self.send(b"", "text/plain", 302, [("Location", f"http://{self.connection.getsockname()[0]}:{desk.port}/")])
        elif path == "/home" or path == "/" and not desk.has_door:
            self.send(b"", "text/plain", 302, [("Location", f"http://{self._host}:{desk.home}/")])
        elif path in PAGES:
            file, kind = PAGES[path]
            self.send(file.read_bytes(), kind)
        elif path.startswith("/get/"):
            self._give(desk, path.removeprefix("/get/"))
        elif path == "/api/hello" and desk.has_door:
            self.hello(desk.door, app=desk.files.playing)
        else:
            self.json({"error": "There is no such page"}, 404)

    do_HEAD = do_GET

    def _give(self, desk, number):
        gift = desk.giving.find(number, self.client_address[0])
        if gift is None:
            self.json({"error": "This address is not good any more"}, 404)
            return
        step_back()
        try:
            wanted = self.headers.get("Range", "")
            desk.giving.send(gift, self, wanted if self.headers.get("If-Range", f'"{gift.mark}"') == f'"{gift.mark}"' else "")
        except Refused as error:
            self.json({"error": str(error)}, 404)

    def do_POST(self):
        if not self._host:
            self._send_away("Use the page", 403)
        elif self.path == "/api/piece":
            self._piece(self.server.page)
        elif self.path in ("/api/code", "/api/enter", "/api/do"):
            super().do_POST()
        else:
            self._send_away("There is no such page", 404)

    def _piece(self, desk):
        length, note = self.headers.get("Content-Length", ""), self.headers.get("X-Pi-Home-Piece", "").split()
        if self.headers.get("X-Pi-Home") != "1" or len(note) != 2 or not desk.has_door:
            self._send_away("Use the page", 403)
        elif not re.fullmatch(r"\d{1,9}", length) or int(length) > PIECE_MOST:
            self._send_away("Too much", 413)
        else:
            try:
                facts = desk.door.read(*note)
                self.json(self._write(desk, facts, int(length)))
            except ValueError as error:
                self._send_away(str(error), 403)
            except Refused as error:
                self._send_away(str(error), 409)

    def _write(self, desk, facts, length):
        if not desk.hands.acquire(blocking=False):
            raise Refused("Too many files at once.")
        try:
            step_back()
            self.expect(length)
            return desk.files.write(facts.get("id"), facts.get("at"), facts.get("turn"), length, facts.get("sum"), self.rfile.readinto1, lambda: hang_up(self.connection))
        finally:
            desk.hands.release()

    def _send_away(self, why, code):
        """A browser only reads an answer once it has sent what it wanted to. So this takes a little of that and forgets it."""
        self.json({"error": why}, code)
        try:
            self.connection.shutdown(socket.SHUT_WR)
            self.line.expect(PIECE, 2.0)
            while self.rfile.read1(65_536):
                pass
        except OSError:
            pass


class Desk:
    """Serves until ``close``. ``home``: the port of the page with the apps."""

    def __init__(self, files, *, door=None, share=None, net=None, port=PORT, host="", home=8080):
        self.files, self.door, self.share, self.net, self.home = files, door, share, net, home
        self.address, self._server, self.giving = (host, port), None, Giving(files)
        self.hands, self._over = threading.BoundedSemaphore(AT_ONCE), threading.Event()
        self._thread = threading.Thread(target=self._serve, daemon=True, name="files")
        self._thread.start()

    def _serve(self):
        while not self._over.is_set():
            try:
                self._server = Server(self.address, Clerk)
            except OSError as error:
                log.warning("port %d is taken: %s", self.address[1], error)
                self._over.wait(RETRY)
                continue
            self._server.page = self
            with self._server:
                self._server.serve_forever(WAKE)
            return

    @property
    def port(self):
        return self._server.server_port if self._server else self.address[1]

    @property
    def has_door(self):
        return self.door is not None

    def ending(self):
        """What comes behind the address of this Raspberry Pi in a code for cameras. It lets a phone in without typing."""
        return f":{self.port}/#{self.door.invite()}" if self.door is not None else f":{self.port}/"

    # -- for pages that know the code --------------------------------------------------------------
    def do(self, what, words, client):
        """{"value"} or {"error"}."""
        files = self.files
        try:
            if what == "files":
                return {"value": self._everything()}
            if what == "look":
                return {"value": files.look(words.get("folder"))}
            if what == "check":
                names = words.get("names")
                return {"value": {"files": files.check(words.get("folder"), names if isinstance(names, list) else []), "room": files.room()}}
            if what == "begin":
                files.tidy()
                return {"value": files.begin(words.get("folder"), words.get("name"), words.get("size"), words.get("modified"), words.get("how", ""), client)}
            if what == "rest" and isinstance(words.get("id"), str):
                files.rest(words["id"])
                return {"value": True}
            if what == "delete":
                files.delete(words.get("folder"), words.get("name"))
                return {"value": files.look(words.get("folder"))}
            if what in ("make", "rename"):
                more = (words.get("new"),) if what == "rename" else ()
                return {"value": {"name": getattr(files, what)(words.get("folder"), words.get("name"), *more)}}
            if what == "get":
                return {"value": self.giving.offer(words.get("folder"), words.get("name"), client)}
            if what in ("got", "stop"):
                numbers = [number for number in words.get("ids", ()) if isinstance(number, str)] if isinstance(words.get("ids"), list) else []
                for number in numbers if what == "stop" else ():
                    self.giving.stop(number)
                return {"value": self.giving.states(numbers)}
            if what == "share" and self.share is not None:
                self.share.switch(words.get("on") is True, renew=words.get("renew") is True)
                return {"value": self._everything()}
        except Refused as error:
            return {"error": str(error)}
        return {"error": "That is not possible."}

    def _everything(self):
        files = self.files
        return {
            "folders": [{"path": folder.path, "title": folder.title, "about": folder.about, "types": folder.types, "count": files.count(folder)} for folder in files.folders.values()],
            "room": files.room(), "app": files.playing, "piece": PIECE, "share": shares.describe(self.share, self.net) if self.share is not None else None,
        }

    def close(self):
        self._over.set()
        while self._thread.is_alive():
            if self._server:
                self._server.shutdown()     # also right if it is only about to start
            self._thread.join(0.05)
