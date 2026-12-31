"""The apps that are installed: every folder with a ``pi-home.json`` in it.

{
  "name": "Motion Studio",
  "about": "Visuals that react to music",
  "cover": "docs/cover.jpg",
  "command": ["python3", "-u", "-m", "motion_studio.app"],
  "environment": {"SDL_AUDIODRIVER": "alsa"},
  "handover": true,
  "packages": ["python3-opencv"],
  "data": [".motion_studio_config.json", ".local/share/motion_studio"],
  "cache": [".cache/motion_studio"],
  "folders": [{"path": "Music", "title": "Music", "types": [".mp3"]}]
}

Only ``name`` and ``command`` are needed. The command runs in the folder of the
file. ``cover`` is a square picture. An app with ``handover`` tells when it is
ready to draw, so that the display does not stay black until then. The README
says how. ``packages`` are those of Raspberry Pi OS that the app needs. The
installer and the store look after them. ``data`` are the files and folders in the
home folder in which the app remembers something. They stay when it is uninstalled,
unless somebody wants them to go as well. So that no app can claim what belongs to
others, every word of the name of the app has to be in their names. ``cache`` are those
that the app makes or gets again by itself. Pi Home may empty them at any time while the
app is not on, so nothing else may be in there. They may lie in one of ``data``. If the app
needs hours to make one of them again, it is an object instead of a path:
{"path": ".cache/my_app/pictures", "title": "Pictures of films", "loss": "Films show their title until ..."}.
Then it only goes when somebody says so, after reading the loss, or as the last thing when the card
is full. ``idle`` is a command like the first one, for work that takes hours. It runs while nobody
uses the Raspberry Pi, and may be ended at any moment. See idle.py. ``folders`` are those that
people fill with films, games and so on. See files.py. ``controls`` are the buttons that a phone
shows for this app, see controls.py. ``"page": false`` says that it has no page of its own at port
8080. Pi Home then keeps that address, and leads to the picture. ``"tells": true`` says that the
app writes what its buttons do (controls.py) as soon as it hears them, so a phone waits for that.
``"colors": {"ground": "#140d21", "accent": "#ff4fa0"}`` are those of the app, for the page of
a phone that shows it: what is around the picture, and what somebody presses. The ground has
to be a dark one.
"""

import contextlib
from dataclasses import dataclass, field
import json
import logging
import os
from pathlib import Path
import re
import sys

from . import controls
from .files import read_folders

log = logging.getLogger(__name__)

MANIFEST = "pi-home.json"
PACKAGE = re.compile(r"[a-z0-9][a-z0-9+.-]*[a-z0-9+]")  # for apt a minus at the end means "remove it"
DATA = re.compile(r"\.\w[\w.-]*(/\w[\w .-]*)*")
COLOR, DARKEST = re.compile(r"#[0-9A-Fa-f]{6}"), 96
SHARED = ".local/share/", ".local/state/", ".config/", ".cache/"    # in these many programs have a place of their own
PLACES = "~/*", "~/apps/*", "/opt/*"  # where to look, unless PI_HOME_APPS says something else


@dataclass(frozen=True)
class Costly:
    """A cache that the app needs hours to make again."""
    path: str
    title: str              # what it is, for people
    loss: str               # what is different without it, and for how long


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
    folders: tuple = ()
    cache: tuple = ()
    costly: tuple = ()
    idle: tuple = ()        # the command for its work while nobody is here
    page: bool = True           # whether it has one of its own, for phones
    controls: dict | None = field(default=None, hash=False)
    colors: dict | None = field(default=None, hash=False)
    tells: bool = False         # whether it says by itself when it hears a press


def text(value, most):
    """Words that can be drawn, in one line, or "" if this is something else."""
    return "".join(letter for letter in " ".join(value.split()) if letter.isprintable())[:most].strip() if isinstance(value, str) else ""


def _is_word(value):
    """Whether the system takes this for the command and the environment of a program."""
    try:
        return isinstance(value, str) and b"\0" not in os.fsencode(value)
    except UnicodeEncodeError:
        return False


def _is_its_own(path, name):
    """Whether a file or folder in the home folder can only belong to the app with this name."""
    if any(shared.startswith(f"{path}/") for shared in SHARED):
        return False    # an app with the name "Config" would own the settings of everybody
    own = next((path[len(shared):] for shared in SHARED if path.startswith(shared)), path).split("/")[0].lower()
    words = re.findall(r"[^\W_]+", name.lower())
    return bool(words) and all(word in own for word in words) and "pi_home" not in own


def _is_around(path, other):
    """Whether something in the home folder is the same as another thing there, or has it in it."""
    return f"{other}/".startswith(f"{path}/")


def _read_colors(value):
    """{"ground", "accent"}, or None if it is no such thing. A page beside a film may not be bright."""
    if not isinstance(value, dict) or not all(isinstance(value.get(name), str) and COLOR.fullmatch(value[name]) for name in ("ground", "accent")):
        return None
    if max(bytes.fromhex(value["ground"][1:])) > DARKEST:
        return None
    return {name: value[name].lower() for name in ("ground", "accent")}


def _read_cache(value, name, kept):
    """What Pi Home may empty: (paths, those that take hours to make again). An entry that could be more than a cache does not count, and the app is there all the same."""
    found, costly = [], []
    for entry in value if isinstance(value, list) else [value]:
        facts = entry if isinstance(entry, dict) else {"path": entry, "title": name, "loss": name}
        path, title, loss = facts.get("path"), text(facts.get("title"), 40), text(facts.get("loss"), 160)
        own = isinstance(path, str) and DATA.fullmatch(path) and _is_its_own(path, name)
        if not own or not title or not loss or any(_is_around(path, other) and not (path == other and path.startswith(".cache/")) for other in kept):
            log.warning("%s: this is not only a cache of its own: %s", name, entry)
        elif isinstance(entry, dict):
            costly.append(Costly(path, title, loss))
        else:
            found.append(path)
    for one in costly:      # what lies around it or in it would take it along, or a part of it
        found = [path for path in found if not _is_around(path, one.path) and not _is_around(one.path, path)]
    costly = [one for at, one in enumerate(costly) if not any(_is_around(one.path, other.path) or _is_around(other.path, one.path) for other in costly[:at])]
    return tuple(dict.fromkeys(found)), tuple(costly)


def _read_idle(value, name):
    if isinstance(value, list) and all(map(_is_word, value)):
        return tuple(value)
    log.warning("%s: the command for its work has to be a list of words", name)
    return ()


def read(file):
    """The app that a file describes. ValueError if it makes no sense."""
    try:
        data = json.loads(file.read_text(encoding="utf-8"))
    except RecursionError as error:
        raise ValueError("it is too deep") from error
    if not isinstance(data, dict):
        raise ValueError("it has to be an object")
    name, command, environment = text(data.get("name"), 40), data.get("command"), data.get("environment", {})
    if not name:
        raise ValueError("it has no name")
    if not isinstance(command, list) or not command or not all(map(_is_word, command)):
        raise ValueError("the command has to be a list of words")
    if not isinstance(environment, dict) or not all(re.fullmatch(r"[A-Za-z_]\w*", key) and _is_word(value) for key, value in environment.items()):
        raise ValueError("the environment has to be an object with texts")
    packages = data.get("packages", [])
    if not isinstance(packages, list) or not all(isinstance(package, str) and PACKAGE.fullmatch(package) for package in packages):
        raise ValueError("the packages have to be a list of names")
    kept = data.get("data", [])
    if not isinstance(kept, list) or not all(isinstance(path, str) and DATA.fullmatch(path) and _is_its_own(path, name) for path in kept):
        raise ValueError("the data have to be a list of files and folders that have the name of this app")
    folder, cover = file.parent, None
    if isinstance(data.get("cover"), str):
        cover = (folder / data["cover"]).resolve()
        if not cover.is_relative_to(folder.resolve()) or not cover.is_file():
            log.warning("%s: there is no picture %s", file, data["cover"])
            cover = None
    return App(folder.name, name, folder, tuple(command), text(data.get("about"), 80), cover, environment, data.get("handover") is True, tuple(packages), tuple(kept), read_folders(data.get("folders", [])), *_read_cache(data.get("cache", []), name, kept), _read_idle(data.get("idle", []), name),
               data.get("page") is not False, controls.read(data["controls"]) if "controls" in data else None, _read_colors(data.get("colors")), data.get("tells") is True)


def _named():
    return [place for place in os.environ.get("PI_HOME_APPS", "").split(os.pathsep) if place]


def _files(places):
    """Every file that describes an app, in the order in which they count."""
    for place in places:
        place = Path(place).expanduser()
        yield from sorted(Path(place.anchor).glob(str(place.relative_to(place.anchor) / MANIFEST)))


def stamp():
    """Something that is different as soon as an app has come, gone or changed, also if somebody has done that by hand."""
    found = []
    for file in _files(_named() or PLACES):
        with contextlib.suppress(OSError):      # it has gone at this moment
            found.append((file, file.stat().st_mtime_ns))
    return found


def find(places=None, *, wrong=None):
    """All apps, in the order of their names. ``wrong`` is a list that gets the files that make no sense, and the folders that somebody has named and that are not there."""
    named = _named()
    if wrong is not None and not places:
        wrong += [place for place in named if not Path(place).expanduser().parent.is_dir()]
    found = {}
    for file in _files(places or named or PLACES):
        try:
            app = read(file)
        except (OSError, ValueError) as error:
            log.warning("%s is left out: %s", file, error)
            if wrong is not None:
                wrong.append(file)
            continue
        found.setdefault(app.id, app)
    return sorted(found.values(), key=lambda app: app.name.lower())


if __name__ == "__main__":  # the installer asks for this list. storage.sh does so with --all, because it removes what nobody needs: then all of it or an error
    broken = []
    print(*sorted({package for app in find(wrong=broken) for package in app.packages}))
    sys.exit(1 if broken and "--all" in sys.argv else 0)
