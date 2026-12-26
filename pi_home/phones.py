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
        self._known, self._link = {}, ""        # the public key, and (name, since when). link: a secret in the address for programs such as OBS
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            self._known = {str(key): (str(name), int(since)) for key, (name, since) in data["phones"].items()}
            self._link = str(data["link"])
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
        """One of them, or all, and then also the address for programs."""
        with self._lock:
            if key is None:
                self._known, self._link = {}, ""
            else:
                self._known.pop(key, None)
            self._save()

    def link(self):
        with self._lock:
            if not self._link:
                self._link = secrets.token_urlsafe(18)
                self._save()
            return self._link

    def opens(self, link):
        return bool(self._link) and isinstance(link, str) and secrets.compare_digest(link.encode(), self._link.encode())

    def _save(self):
        fresh = self.path.with_suffix(".new")
        try:
            with os.fdopen(os.open(fresh, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w", encoding="utf-8") as file:
                json.dump({"phones": self._known, "link": self._link}, file)
                file.flush()
                os.fsync(file.fileno())
            fresh.replace(self.path)
        except OSError as error:
            log.warning("cannot remember the phones: %s", error)
