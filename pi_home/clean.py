"""What can be deleted without anybody missing it, and doing that without ever touching anything else.

Every path is looked at part by part before something goes: no "..", no link on the way,
and never the home folder itself. A link in a folder that is emptied goes, and what it
leads to stays.
"""

from dataclasses import dataclass
import logging
import os
from pathlib import Path
import re
import stat
import time

from .files import is_folder, is_link
from .scales import weight

log = logging.getLogger(__name__)

DEBS = Path("/var/cache/apt/archives")          # what apt has downloaded
LOGS = Path("/var/log")
JOURNAL = 20_000_000                            # bytes of the journal that stay. storage.sh has the same number
OLD = 14 * 86_400.0                             # seconds after which a log that has been put aside may go. storage.sh has the same
ASIDE = re.compile(r".+\.(gz|xz|old|\d+)")      # how logrotate calls those
SHARED = ".cache/pip", ".cache/thumbnails", ".cache/mesa_shader_cache", ".cache/mesa_shader_cache_db"       # caches in the home folder that belong to no app


@dataclass(frozen=True)
class Waste:
    """Something that can go. ``root``: only the helper of the installer can remove it."""
    kind: str               # "downloads", "packages", "logs", "leftovers" or "caches"
    size: int               # bytes
    of: tuple = ()          # names of apps or packages, if it is about some
    root: bool = False


WORDS = {
    "downloads": "Downloaded packages, already installed", "packages": "Programs that no app needs any more", "logs": "Old logs",
    "leftovers": "Leftovers of interrupted downloads", "caches": "Caches, which come back by themselves",
}


# -- where something is -----------------------------------------------------------------------
def reach(place, name):
    """The path of something in a folder, such as ".cache/arcade" in the home folder. None if it is not there, or if the way there could lead out of the folder."""
    path, parts = Path(place), name.split("/")
    for number, part in enumerate(parts):
        if part in ("", ".", "..") or "\0" in part or os.sep in part or os.altsep and os.altsep in part:
            return None
        path = path / part
        try:
            facts = os.lstat(path)
        except (OSError, ValueError):
            return None
        if is_link(facts) or number < len(parts) - 1 and not stat.S_ISDIR(facts.st_mode):
            return None
    return path


def _touches(one, other):
    """Whether one of two paths lies in the other one, or both are the same."""
    return one == other or one in other.parents or other in one.parents


def caches(app, everything, files):
    """The caches of an app that are there. ``everything``: all apps, because none may name what belongs to another one. ``files``: the folder of people."""
    return _of(app, app.cache, everything, files)


def costly(app, everything, files):
    """[(apps.Costly, its path)] of those that are there."""
    return [(one, path) for one in app.costly for path in _of(app, (one.path,), everything, files)]


def _of(app, names, everything, files):
    home, found = Path.home().resolve(), []
    for name in names:
        path = reach(home, name)
        if path is None:
            continue
        others = [home / theirs for other in everything if other.name != app.name for theirs in (*other.data, *other.cache, *(one.path for one in other.costly))]
        others += [other.folder.resolve() for other in everything] + [Path(files).resolve()]
        if any(_touches(path, other) for other in others):
            log.warning("%s: %s belongs to something else as well, so it stays", app.name, name)
        elif not any(_touches(path, one) for one in found):
            found.append(path)
    return found


def shared():
    """Caches in the home folder that every program may use."""
    return [path for path in (reach(Path.home().resolve(), name) for name in SHARED) if path is not None]


def empty(path, clear, stop=lambda: False):
    """Delete what is in a folder, but not the folder itself, or delete a file. ``clear`` deletes one thing. Returns whether all of it is gone."""
    if not is_folder(path):
        return clear(path)
    good, disk = True, os.lstat(path).st_dev
    with os.scandir(path) as entries:
        names = [entry.name for entry in entries]
    for name in names:
        if stop():
            return False
        one = path / name
        try:
            if os.lstat(one).st_dev == disk:        # not what somebody has mounted in there
                good = clear(one) and good
        except FileNotFoundError:
            pass
    return good


# -- what the system has left behind -----------------------------------------------------------
def _files(folder):
    """[(path, facts)] of the files in a folder, as far as this user may look at them."""
    found = []
    try:
        with os.scandir(folder) as entries:
            for entry in entries:
                if entry.is_file(follow_symlinks=False):
                    found.append((entry.path, entry.stat(follow_symlinks=False)))
    except OSError:
        pass
    return found


def downloads():
    """Bytes of the packages that apt has kept after installing them."""
    return sum(weight(facts) for folder in (DEBS, DEBS / "partial") for path, facts in _files(folder) if path.endswith(".deb") or folder.name == "partial")


def old_logs():
    """Bytes of the journal that are too many, and of logs that were put aside long ago. The storage helper removes the same."""
    journal = sorted(((facts.st_mtime, weight(facts), path) for folder in _folders(LOGS / "journal") for path, facts in _files(folder)), reverse=True)
    most, gone = JOURNAL, 0
    for _, size, path in journal:       # the newest first. Only those with an @ in their name are complete, and may go
        most -= size
        if most < 0 and "@" in os.path.basename(path):
            gone += size
    until = time.time() - OLD
    return gone + sum(weight(facts) for folder in (LOGS, *_folders(LOGS)) if folder.name != "journal"
                      for path, facts in _files(folder) if ASIDE.fullmatch(os.path.basename(path)) and facts.st_mtime < until)


def _folders(folder):
    try:
        with os.scandir(folder) as entries:
            return [Path(entry.path) for entry in entries if entry.is_dir(follow_symlinks=False)]
    except OSError:
        return []
