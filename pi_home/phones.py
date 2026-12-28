"""Phones and computers that may look at the display again without a new code.

A page that wants that makes a pair of keys and keeps it. Pi Home only remembers the
public half. Whoever has the other half can prove that each time, and nobody else learns
anything from that (see ``Door.back`` in seal.py).
"""

import json
import logging
import os
from pathlib import Path
import secrets
import threading
import time

log = logging.getLogger(__name__)

FILE = Path.home() / ".pi_home_phones.json"
MOST = 30


class Phones:
    def __init__(self, path=None):
        self.path, self._lock = path or FILE, threading.Lock()
        self._known, self._links = {}, {}        # the public key, and (name, since when). links: {a secret in the address for programs such as OBS: the key of the page that has asked for it}
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            self._known = {str(key): (str(name), int(since)) for key, (name, since) in data["phones"].items()}
            self._links = {str(link): str(key) for link, key in data.get("links", {}).items()} | ({str(data["link"]): ""} if data.get("link") else {})        # once there was one for everybody
        except FileNotFoundError:
            pass
        except (OSError, ValueError, KeyError, TypeError, AttributeError) as error:
            log.warning("cannot read %s: %s", self.path, error)

    def __len__(self):
        return len(self._known)

    def __contains__(self, key):
        return key in self._known

    @property
    def names(self):
        return tuple(name for name, _ in self._known.values())

    def keep(self, key, name):
        with self._lock:
            self._known[key] = (name, int(time.time()))
            while len(self._known) > MOST:
                del self._known[next(iter(self._known))]
            self._save()

    def forget(self, key=None):
        """One of them, or all, and with each also the address for programs that it has made."""
        with self._lock:
            if key is None:
                self._known, self._links = {}, {}
            else:
                self._known.pop(key, None)
                self._links = {link: owner for link, owner in self._links.items() if owner != key}
            self._save()

    def link(self, key):
        """The secret for the programs of this phone."""
        with self._lock:
            found = next((link for link, owner in self._links.items() if owner == key), None)
            if found is None:
                found = secrets.token_urlsafe(18)
                self._links[found] = key
                while len(self._links) > MOST:
                    del self._links[next(iter(self._links))]
                self._save()
            return found

    def opens(self, link):
        """The key of the page that has made this secret, or None if it is none."""
        found = None
        if isinstance(link, str):
            for known, owner in tuple(self._links.items()):
                if secrets.compare_digest(link.encode(), known.encode()):
                    found = owner
        return found

    def _save(self):
        fresh = self.path.with_suffix(".new")
        try:
            with os.fdopen(os.open(fresh, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w", encoding="utf-8") as file:
                json.dump({"phones": self._known, "links": self._links}, file)
                file.flush()
                os.fsync(file.fileno())
            fresh.replace(self.path)
        except OSError as error:
            log.warning("cannot remember the phones: %s", error)
