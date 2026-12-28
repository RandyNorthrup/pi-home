"""What the home screen remembers, in one small file."""

import contextlib
import json
import logging
import os
from pathlib import Path
import threading

log = logging.getLogger(__name__)

FILE = Path.home() / ".pi_home.json"
OPTIONS = {"theme": ("light", "dark"), "start": ("home", "last"), "saver": (3, 10, 1), "hotspot": ("automatic", "always", "never"), "watch": ("on", "off"), "idle": ("on", "off")}
# The first one counts until somebody chooses.
# saver: minutes without a touch until the screen saver comes
# hotspot: "automatic" means that it is on while there is no other network
# watch: whether phones and computers may show the display
# idle: whether apps may work while nobody uses the Raspberry Pi


class Settings:
    def __init__(self, path=None):
        self.path = path or FILE
        self.theme, self.start, self.saver, self.hotspot, self.watch, self.idle = (options[0] for options in OPTIONS.values())
        self._lock = threading.Lock()
        self.running = ""       # the app that is on, to go on with it after a power cut
        self.sound = ""         # the output for sound that somebody has chosen (see sound.py)
        self.worked = {}        # what apps have done while nobody was here (see idle.py)
        self.met = []           # headphones and speakers with Bluetooth that have played here before
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            for name, options in OPTIONS.items():
                if data.get(name) in options:
                    setattr(self, name, data[name])
            self.running, self.sound = str(data.get("running", "")), str(data.get("sound", ""))
            self.met = [str(node) for node in data.get("met", ())]
            self.worked = dict(data.get("worked", {}))
        except FileNotFoundError:
            pass
        except (OSError, ValueError, AttributeError, TypeError) as error:
            log.warning("cannot read %s: %s", self.path, error)

    def change(self, **values):
        with self._lock:
            for name, value in values.items():
                setattr(self, name, value)
            fresh = self.path.with_suffix(".new")
            try:
                with fresh.open("w", encoding="utf-8") as file:
                    json.dump({**{name: getattr(self, name) for name in OPTIONS}, "running": self.running, "sound": self.sound, "met": self.met, "worked": self.worked}, file)
                    file.flush()
                    os.fsync(file.fileno())
                fresh.replace(self.path)
            except OSError as error:
                log.warning("cannot save the settings: %s", error)
                with contextlib.suppress(OSError):
                    fresh.unlink(missing_ok=True)       # the card is full
