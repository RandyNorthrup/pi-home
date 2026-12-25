"""What the home screen remembers, in one small file."""

import json
import logging
import os
from pathlib import Path

log = logging.getLogger(__name__)

FILE = Path.home() / ".pi_home.json"
OPTIONS = {"theme": ("light", "dark"), "start": ("home", "last"), "saver": (3, 10, 1)}  # the first one counts until somebody chooses
# saver: minutes without a touch until the screen saver comes


class Settings:
    def __init__(self, path=None):
        self.path = path or FILE
        self.theme, self.start, self.saver = (options[0] for options in OPTIONS.values())
        self.running = ""       # the app that is on, to go on with it after a power cut
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            for name, options in OPTIONS.items():
                if data.get(name) in options:
                    setattr(self, name, data[name])
            self.running = str(data.get("running", ""))
        except FileNotFoundError:
            pass
        except (OSError, ValueError, AttributeError) as error:
            log.warning("cannot read %s: %s", self.path, error)

    def change(self, **values):
        for name, value in values.items():
            setattr(self, name, value)
        fresh = self.path.with_suffix(".new")
        try:
            with fresh.open("w", encoding="utf-8") as file:
                json.dump({**{name: getattr(self, name) for name in OPTIONS}, "running": self.running}, file)
                file.flush()
                os.fsync(file.fileno())
            fresh.replace(self.path)
        except OSError as error:
            log.warning("cannot save the settings: %s", error)
