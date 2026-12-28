"""Keeps what the page about the network sends unreadable for others who listen.

The page has to come over plain HTTP, because a browser accepts no certificate
of a Raspberry Pi. So the page and this program agree on a secret themselves
(X25519), and seal every message with it (XSalsa20-Poly1305), with TweetNaCl in
the browser and libsodium here. A code on the TV proves that whoever opens the
page is in front of it. SECURITY.md says what this protects from, and what not.
"""

import base64
import binascii
from collections import OrderedDict
import hmac
import json
import logging
import os
import secrets
import threading
import time

from nacl.exceptions import CryptoError
from nacl.public import Box, PrivateKey, PublicKey

log = logging.getLogger(__name__)

LETTERS = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"  # without those that look alike
LENGTH = 6
TRIES = 5               # wrong codes until there is a new one
IDLE = 3600.0           # seconds until a page has to give the code again
SHOWN = 180.0           # seconds that a code is good for after somebody has asked for it
MOST = 20               # pages at the same time
INVITED = 90.0          # seconds that a code for cameras is good for after the display has shown it last. A phone needs a moment to open the page


def _bytes(text):
    try:
        return base64.b64decode(text, validate=True)
    except (binascii.Error, TypeError, ValueError):
        raise ValueError("not a message") from None


def _text(data):
    return base64.b64encode(data).decode()


class _Session:
    """``known``: whether it came in as a phone that somebody has let in before, and not with a code of today."""

    def __init__(self, box, key, known=False):
        self.box, self.key, self.known, self.count, self.used = box, key, known, 0, time.monotonic()


class Door:
    """Who has seen the code on the TV may come in. ``note`` is a file for the code, for a Raspberry Pi without a display."""

    def __init__(self, note=None):
        self._note, self.free = note, lambda address: False      # free: whether the phone with this address needs no code, because there is no display that could show one
        self._secret = PrivateKey.generate()
        self.public = _text(bytes(self._secret.public_key))
        self._lock = threading.Lock()
        self._sessions = OrderedDict()
        self._until, self._wrong = 0.0, 0
        self._invited, self._pass = 0.0, ""
        self.code = self._new()

    @staticmethod
    def _new(length=LENGTH):
        return "".join(secrets.choice(LETTERS) for _ in range(length))

    # -- the code on the TV ------------------------------------------------------------------
    def show(self, address=""):
        """Somebody wants to see the code. The answer is a code only for a phone that needs none from the display."""
        if self.free(address):
            return self.invite()
        with self._lock:
            if not self.visible:
                self.code, self._wrong = self._new(), 0
            self._until = time.monotonic() + SHOWN
            self._write(self.code)
        return ""

    def hide(self):
        self._until = 0.0
        self._write("")

    def _write(self, code):
        """Only the user of the Raspberry Pi can read it, over SSH."""
        if self._note is None:
            return
        try:
            if code:
                with os.fdopen(os.open(self._note, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w") as file:
                    file.write(f"{code}\n")
            else:
                self._note.unlink(missing_ok=True)
        except OSError as error:
            log.debug("the code is only on the display: %s", error)

    @property
    def visible(self):
        return time.monotonic() < self._until

    def invite(self, seconds=INVITED):
        """A code that nobody has to type, because it is in a picture for the camera of a phone. Whoever can see that is in front of the display as well."""
        with self._lock:
            if time.monotonic() >= self._invited:
                self._pass = self._new(16)
            self._invited = max(self._invited, time.monotonic() + seconds)
            return self._pass

    # -- pages -------------------------------------------------------------------------------
    def enter(self, data):
        """{"key", "sealed": {"code"}} from a page. Returns its answer, or raises ValueError if the code is wrong."""
        try:
            box = Box(self._secret, PublicKey(_bytes(data["key"])))
            code = json.loads(box.decrypt(_bytes(data["sealed"])))["code"]
        except (KeyError, TypeError, ValueError, CryptoError):
            raise ValueError("not a message") from None
        with self._lock:
            code = code.strip().upper().encode("utf-8", "replace") if isinstance(code, str) else b""
            invited = time.monotonic() < self._invited and hmac.compare_digest(code, self._pass.encode())
            good = invited or self.visible and hmac.compare_digest(code, self.code.encode())
            if not good:
                self._wrong += self.visible
                if self._wrong >= TRIES:
                    self.code, self._wrong = self._new(), 0
                    self._write(self.code)
                raise ValueError("wrong code")
            if not invited:
                self.hide()
            return self._let_in(_Session(box, data["key"]))

    def back(self, data, phones):
        """{"key", "sealed": {"again"}} from a page that ``phones`` remembers. It proves with its key who it is, and nobody can do that in its place.

        Whoever only repeats what such a page has sent gets an answer that they cannot read, and cannot say anything afterwards.
        """
        try:
            key = _text(_bytes(data["key"]))
            box = Box(self._secret, PublicKey(_bytes(key)))
            if key not in phones or json.loads(box.decrypt(_bytes(data["sealed"])))["again"] is not True:
                raise ValueError
        except (KeyError, TypeError, ValueError, CryptoError):
            raise ValueError("unknown page") from None
        with self._lock:
            for number in [number for number, session in self._sessions.items() if session.known and session.key == key][:-3]:
                del self._sessions[number]      # a phone has a few pages at most, and may not push out those of others
            return self._let_in(_Session(box, key, known=True))

    def admit(self, key):
        """A page that needs no code, because somebody at the Raspberry Pi has said yes to it. Like a phone that is known, it may only look at the display and press buttons."""
        with self._lock:
            return self._let_in(_Session(Box(self._secret, PublicKey(_bytes(key))), key, known=True))

    def drop(self, key):
        """This page is out."""
        with self._lock:
            for number in [number for number, session in self._sessions.items() if session.key == key]:
                del self._sessions[number]

    def _let_in(self, session):
        number = secrets.token_urlsafe(18)
        self._sessions[number] = session
        while len(self._sessions) > MOST:
            self._sessions.popitem(last=False)
        return {"session": number, "sealed": _text(bytes(session.box.encrypt(b'{"ok": true}')))}

    def open(self, data, *, known=False):
        """(session, message) of a page that has come in before. Raises ValueError for everything else.

        ``known``: whether that may be one without a code of today. It may look at the display, but not change the network.
        """
        try:
            with self._lock:
                session = self._sessions[data["session"]]
                if time.monotonic() - session.used > IDLE:
                    del self._sessions[data["session"]]
                    raise KeyError
                if session.known and not known:
                    raise KeyError
            message = json.loads(session.box.decrypt(_bytes(data["sealed"])))
            count = message["count"]
        except (KeyError, TypeError, ValueError, CryptoError):
            raise ValueError("unknown page") from None
        with self._lock:
            if type(count) is not int or count <= session.count:  # somebody repeats what has been sent before
                raise ValueError("unknown page")
            session.count, session.used = count, time.monotonic()
        return session, message

    def read(self, number, sealed):
        """A message that comes beside the others and so is not counted with them. Who reads it has to make sure that it is not an old one."""
        try:
            with self._lock:
                session = self._sessions[number]
                if session.known or time.monotonic() - session.used > IDLE:
                    raise KeyError
            message = json.loads(session.box.decrypt(_bytes(sealed)))
        except (KeyError, TypeError, ValueError, CryptoError):
            raise ValueError("unknown page") from None
        if not isinstance(message, dict):
            raise ValueError("unknown page")
        session.used = time.monotonic()
        return message

    @staticmethod
    def answer(session, count, value):
        """``count`` ties the answer to its question."""
        return {"sealed": _text(bytes(session.box.encrypt(json.dumps({"to": count, "value": value}).encode())))}
