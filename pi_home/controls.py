"""Which buttons a phone shows for what is on the display.

An app says it in its ``pi-home.json``, once for all of it, or while it runs, in the file that
the variable ``PI_HOME_CONTROLS`` names: then a game for one console can have other buttons
than the menu before it. What nobody uses is not shown.

{
  "name": "Super Nintendo",
  "way": "cross",
  "buttons": {"a": "B", "b": "A", "x": "Y", "y": "X", "lb": "L", "rb": "R", "select": "Select", "start": "Start", "select+start": "Menu"}
}

``buttons``: what a button does or what is written on it, for each that there is. They have the
names of an Xbox controller, by their place: "a" is the lower one, "b" the right one, "x" the
left one, "y" the upper one, then "lb", "rb", "lt", "rt", "select", "start", "ls" and "rs" for
sticks that are pressed. Two with a "+" are pressed together. ``way``: "cross", "stick",
"both", or "" for something that is only touched. ``look``: whether there is a right stick.
``rows``: for consoles whose buttons stand in rows and not in a diamond, the names from the
left to the right, the upper row first. ``typing``: whether a text is wanted at the moment.
``secret``: whether that is a password. The page then hides what somebody types, and the
keyboard of a phone learns nothing. The app says only yes or no, and nothing about the text.
``menu``: whether there is something to read everywhere. Then no button lies on the picture.
``film``: whether people only look at it. Buttons on the picture then go after some seconds,
and a tap brings them back.
``page``: whether the app needs the port of its own page now (see main.py).
"""

import json
import logging
import os
from pathlib import Path

log = logging.getLogger(__name__)

WAYS = "cross", "stick", "both", ""
NAMES = "a", "b", "x", "y", "lb", "rb", "lt", "rt", "select", "start", "ls", "rs"
LONGEST, NAME = 14, 40      # letters
LARGEST = 4000              # bytes of the file
ROWS, WIDE = 3, 4

HOME = {"name": "", "way": "cross", "look": False, "buttons": {"b": "Back", "a": "OK"}, "rows": [], "typing": False, "secret": False, "menu": True, "film": False}
TYPING = {**HOME, "buttons": {"a": "OK", "b": "Back", "x": "Delete", "y": "Capitals", "start": "Done"}, "typing": True}
EVERYTHING = {
    "name": "", "way": "both", "look": True, "rows": [], "typing": False, "secret": False, "menu": False, "film": False,
    "buttons": {"a": "A", "b": "B", "x": "X", "y": "Y", "lb": "LB", "rb": "RB", "lt": "LT", "rt": "RT", "select": "Select", "start": "Start"},
}


def _words(value, most):
    return "".join(letter for letter in " ".join(value.split()) if letter.isprintable())[:most].strip() if isinstance(value, str) else ""


def _is_button(name):
    parts = name.split("+")
    return len(parts) <= 2 and all(part in NAMES for part in parts)


def read(value):
    """The controls that an app has asked for, complete, or None if that makes no sense. Then the page shows a whole controller."""
    if not isinstance(value, dict) or not isinstance(value.get("buttons", {}), dict) or value.get("way", "cross") not in WAYS:
        return None
    buttons = {name: _words(label, LONGEST) for name, label in value.get("buttons", {}).items() if _is_button(name)}
    buttons = {name: label for name, label in buttons.items() if label}
    rows, wanted = [], value.get("rows")
    if isinstance(wanted, list) and len(wanted) <= ROWS and all(isinstance(row, list) and len(row) <= WIDE for row in wanted):
        rows = [found for row in wanted if (found := [name for name in row if isinstance(name, str) and name in buttons])]
    return {"name": _words(value.get("name"), NAME), "way": value.get("way", "cross"), "buttons": buttons, "rows": rows} | {name: value.get(name) is True for name in ("look", "typing", "secret", "menu", "film")}


class Said:
    """What the app that runs says about itself. Its file is only read again after it has changed."""

    def __init__(self, folder=None):
        folder = folder or os.environ.get("RUNTIME_DIRECTORY")      # systemd makes it, and only this user can read what is in it
        self.path = Path(folder) / "controls.json" if folder else None
        self._seen, self._data = None, {}

    def forget(self):
        """Another app begins."""
        self._seen, self._data = None, {}
        if self.path is not None:
            try:
                self.path.unlink(missing_ok=True)
            except OSError as error:
                log.debug("cannot remove %s: %s", self.path, error)

    @property
    def data(self):
        if self.path is None:
            return {}
        try:
            about = self.path.stat()
            seen = about.st_ino, about.st_mtime_ns, about.st_size
            if seen != self._seen:
                self._seen = seen
                found = json.loads(self.path.read_text(encoding="utf-8")) if about.st_size <= LARGEST else None
                self._data = found if isinstance(found, dict) else {}
        except FileNotFoundError:
            self._seen, self._data = None, {}
        except (OSError, ValueError, RecursionError) as error:      # it is just being written. The next look is soon
            log.debug("the app says something strange about its buttons: %s", error)
        return self._data

    @property
    def wants_page(self):
        return self.data.get("page") is True

    def controls(self, usual):
        """``usual``: what stands in the pi-home.json of the app, or None."""
        found = read(self.data) if "buttons" in self.data or "way" in self.data else None
        return found or usual or EVERYTHING
