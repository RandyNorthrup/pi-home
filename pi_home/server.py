"""The page for phones: the same row of apps, to start one of them.

Whoever is in the Wi-Fi of the Raspberry Pi may choose. Everything else, such as
turning it off, is only possible at the Raspberry Pi itself. While an app is on,
this page is gone and the app has the address for its own.
"""

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from io import BytesIO
import json
import logging
from pathlib import Path
import re
import threading

from PIL import Image

from . import network
from .screen import cover

log = logging.getLogger(__name__)

WEB, ASSETS = Path(__file__).resolve().parent / "web", Path(__file__).resolve().parent / "assets"
FILES = {
    "/": (WEB / "index.html", "text/html; charset=utf-8"), "/home.css": (WEB / "home.css", "text/css; charset=utf-8"),
    "/home.js": (WEB / "home.js", "text/javascript; charset=utf-8"),
    "/medium.ttf": (ASSETS / "MPLUS1p-Medium.ttf", "font/ttf"), "/bold.ttf": (ASSETS / "MPLUS1p-Bold.ttf", "font/ttf"),
}
HEADERS = (
    ("X-Content-Type-Options", "nosniff"), ("X-Frame-Options", "DENY"), ("Referrer-Policy", "no-referrer"),
    ("Content-Security-Policy", "default-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'"),
)
# Addresses that phones and computers open to find out whether a network has a page of its own.
PROBES = {
    "/generate_204", "/gen_204", "/hotspot-detect.html", "/library/test/success.html", "/connecttest.txt", "/ncsi.txt",
    "/canonical.html", "/success.txt", "/redirect", "/fwlink",
}
APPLE = {"/hotspot-detect.html", "/library/test/success.html"}
SUCCESS = b"<HTML><HEAD><TITLE>Success</TITLE></HEAD><BODY>Success</BODY></HTML>"
OWN = re.compile(r"localhost|[\w-]+\.local|raspberrypi|127\.\d+\.\d+\.\d+|10\.\d+\.\d+\.\d+|169\.254\.\d+\.\d+|192\.168\.\d+\.\d+|172\.(1[6-9]|2\d|3[01])\.\d+\.\d+")
LARGEST = 1000
RETRY = 3.0             # seconds until the port is tried again


class Handler(BaseHTTPRequestHandler):
    protocol_version, timeout = "HTTP/1.0", 20  # a new connection for each request, so that none leads here once an app is on

    def log_message(self, *_):
        pass

    def send(self, content, kind, code=200, headers=()):
        self.send_response(code)
        for name, value in (("Content-Type", kind), ("Content-Length", str(len(content))), ("Cache-Control", "no-store"), *HEADERS, *headers):
            self.send_header(name, value)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(content)

    def json(self, value, code=200):
        self.send(json.dumps(value).encode(), "application/json; charset=utf-8", code)

    def do_GET(self):
        page, path = self.server.page, self.path.split("?")[0]
        host = self.headers.get("Host", "").rsplit(":", 1)[0].lower()
        if not OWN.fullmatch(host) or path in PROBES:
            # An iPhone stays in the Wi-Fi once it gets the expected answer.
            if path in APPLE and self.client_address[0] in page.seen:
                self.send(SUCCESS, "text/html")
            else:
                self.send(b"", "text/plain", 302, [("Location", f"http://{network.address()}/")])
        elif path in FILES:
            page.seen.add(self.client_address[0])
            file, kind = FILES[path]
            self.send(file.read_bytes(), kind)
        elif path == "/api/apps":
            self.json({"apps": [{"id": app.id, "name": app.name, "about": app.about} for app in page.apps], "starting": page.starting})
        elif match := re.fullmatch(r"/cover/(\d{1,3})\.jpg", path):
            picture = page.cover(int(match[1]))
            self.send(picture, "image/jpeg") if picture else self.json({"error": "There is no such picture"}, 404)
        else:
            self.json({"error": "There is no such page"}, 404)

    do_HEAD = do_GET

    def do_POST(self):
        length = self.headers.get("Content-Length", "0")
        if not length.isdecimal() or int(length) > LARGEST:
            self.close_connection = True
            self.json({"error": "Too much"}, 413)
            return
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
        if self.path == "/api/start" and self.server.page.start(data.get("id")):
            self.json({"ok": True})
        elif self.path == "/api/clock" and type(data.get("now")) is int and 1.7e12 < data["now"] < 9e12:
            network.set_clock(data["now"])
            self.json({"ok": True})
        else:
            self.json({"error": "That is not possible"}, 400)


class Server(ThreadingHTTPServer):
    daemon_threads, block_on_close = True, False

    def handle_error(self, _request, client):
        log.debug("a request of %s went wrong", client, exc_info=True)


class Page:
    """Serves until ``close``. ``want`` is called with the app that somebody has chosen."""

    seen = set()        # addresses that have opened the page

    def __init__(self, apps, want, port, host=""):
        self.apps, self.want, self.starting = apps, want, ""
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

    def start(self, number):
        app = next((app for app in self.apps if app.id == number), None)
        if app is not None and not self.starting:
            self.starting = app.name
            self.want(app)
        return app is not None

    def cover(self, number):
        if number >= len(self.apps):
            return b""
        with self._lock:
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
