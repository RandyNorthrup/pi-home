"""The apps that are installed: every folder with a ``pi-home.json`` in it.

{
  "name": "Motion Studio",
  "about": "Visuals that react to music",
  "cover": "docs/cover.jpg",
  "command": ["python3", "-u", "-m", "motion_studio.app"],
  "environment": {"SDL_AUDIODRIVER": "alsa"},
  "handover": true,
  "packages": ["python3-opencv"],
  "data": [".motion_studio_config.json", ".local/share/motion_studio"]
}

Only ``name`` and ``command`` are needed. The command runs in the folder of the
file. ``cover`` is a square picture. An app with ``handover`` tells when it is
ready to draw, so that the display does not stay black until then. The README
says how. ``packages`` are those of Raspberry Pi OS that the app needs. The
installer and the store look after them. ``data`` are the files and folders in the
home folder in which the app remembers something. They stay when it is uninstalled,
unless somebody wants them to go as well.
"""

from dataclasses import dataclass, field
import json
import logging
import os
from pathlib import Path
import re

log = logging.getLogger(__name__)

MANIFEST = "pi-home.json"
PACKAGE = re.compile(r"[a-z0-9][a-z0-9+.-]+")
DATA = re.compile(r"\.\w[\w.-]*(/\w[\w .-]*)*")
SHARED = {".local", ".local/share", ".local/state", ".config", ".cache", ".ssh", ".gnupg"}   # they belong to many programs
PLACES = "~/*", "~/apps/*", "/opt/*"  # where to look, unless PI_HOME_APPS says something else


@dataclass(frozen=True)
class App:
    id: str
    name: str
    folder: Path
    command: tuple
    about: str = ""
    cover: Path | None = None
    environment: dict = field(default_factory=dict, hash=False)
    handover: bool = False
    packages: tuple = ()
    data: tuple = ()


def read(file):
    """The app that a file describes. ValueError if it makes no sense."""
    data = json.loads(file.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError("it has to be an object")
    name, command, environment = data.get("name"), data.get("command"), data.get("environment", {})
    if not isinstance(name, str) or not name.strip():
        raise ValueError("it has no name")
    if not isinstance(command, list) or not command or not all(isinstance(word, str) for word in command):
        raise ValueError("the command has to be a list of words")
    if not isinstance(environment, dict) or not all(isinstance(value, str) for value in environment.values()):
        raise ValueError("the environment has to be an object with texts")
    packages = data.get("packages", [])
    if not isinstance(packages, list) or not all(isinstance(name, str) and PACKAGE.fullmatch(name) for name in packages):
        raise ValueError("the packages have to be a list of names")
    kept = data.get("data", [])
    if not isinstance(kept, list) or not all(isinstance(name, str) and DATA.fullmatch(name) and name not in SHARED for name in kept):
        raise ValueError("the data have to be a list of files and folders of this app")
    folder, cover = file.parent, None
    if isinstance(data.get("cover"), str):
        cover = (folder / data["cover"]).resolve()
        if not cover.is_relative_to(folder.resolve()) or not cover.is_file():
            log.warning("%s: there is no picture %s", file, data["cover"])
            cover = None
    return App(folder.name, name.strip()[:40], folder, tuple(command), str(data.get("about", ""))[:80], cover, environment, data.get("handover") is True, tuple(packages), tuple(kept))


def find(places=None):
    """All apps, in the order of their names."""
    places = places or [place for place in os.environ.get("PI_HOME_APPS", "").split(os.pathsep) if place] or PLACES
    found = {}
    for place in places:
        place = Path(place).expanduser()
        for file in sorted(Path(place.anchor).glob(str(place.relative_to(place.anchor) / MANIFEST))):
            try:
                app = read(file)
            except (OSError, ValueError) as error:
                log.warning("%s is left out: %s", file, error)
                continue
            found.setdefault(app.id, app)
    return sorted(found.values(), key=lambda app: app.name.lower())


if __name__ == "__main__":  # the installer asks for this list
    print(*sorted({package for app in find() for package in app.packages}))
