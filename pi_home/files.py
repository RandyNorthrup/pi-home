"""The folder that people fill from a phone or a computer: films, music, pictures, games.

It is ``~/Files``, with a folder for each kind of thing. Apps name theirs in "folders"
of their pi-home.json, and find all of it in the folder that PI_HOME_FILES tells:

    "folders": [{"path": "Games/NES", "title": "Nintendo (NES)", "types": [".nes", ".zip"], "about": "Games for the NES"}]

The folders stay when an app goes, because what is in them belongs to people.

A file comes in pieces (see upload.py) and goes straight to the disk, under a hidden
name in the folder where it belongs. A piece counts once all of it is there and its
checksum is right. How much of a file is there is simply its size. So it goes on where
it stopped, also after a lost connection, a restart or a power cut, and gets its real
name only when it is complete. Nothing is ever overwritten unless somebody has said so.
"""

from collections import OrderedDict
from dataclasses import dataclass, field, replace
import errno
import hashlib
import logging
import os
from pathlib import Path
import re
import secrets
import shutil
import stat
import threading
import time
import unicodedata
import zlib

log = logging.getLogger(__name__)

SPARE = 10 ** 9                     # bytes that always stay free, so that the Raspberry Pi goes on working
MOST = 1_000                        # files of a folder that a page gets to see
LARGEST = 2 ** 42                   # bytes. A file that is larger makes no sense
CHUNK, FLUSH = 256 * 1024, 4 * 1024 * 1024      # how much is in memory, and after how much the disk has to start with it
BACK = 4 * 1024 * 1024              # after a restart, the last bytes come once more. In a power cut, a disk may have lost them
KEEP = 3 * 86_400.0                 # seconds that a file that is not complete waits for its rest
RECENT = 30.0                       # seconds after which nobody is sending any more
DEEP, LONG = 4, 180                 # folders in each other, and bytes of a name. A longer one leaves no room for the hidden name
FOLDERS, KINDS = 60, 60             # that an app may name
PART = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9 ._+&()'-]{0,38}[A-Za-z0-9)+])?")       # of the path of a folder: never hidden, never ".."
KIND = re.compile(r"\.[a-z0-9]{1,10}")
HIDDEN = re.compile(r"\.pi-home-([0-9a-f]{16})-(\d{1,13})-(.+)\.part", re.S)          # check, size and name of a file that is not complete
FORBIDDEN = '<>:"/\\|?*'            # Windows cannot have these in a name
RESERVED = re.compile(r"(con|prn|aux|nul|com\d|lpt\d)(\..*)?", re.I)                   # nor these
PICTURES = ".jpg", ".jpeg", ".png", ".gif", ".webp", ".bmp"

FULL = "There is not enough space. {} are free for files, because 1 GB always stays free for the Raspberry Pi."
GONE = "This folder is not there any more."
LOST = "This upload is not known any more."
MISSING = "There is no such file."
TAKEN = "{} is there already. Please take another name."


class Refused(Exception):
    """The text is for the person who sends or deletes something."""


@dataclass(frozen=True)
class Folder:
    path: str               # in ~/Files, with "/" between its parts
    title: str
    types: tuple = ()       # the ends of the names that belong here, such as ".nes". Empty: everything
    about: str = ""

    def takes(self, name):
        return not self.types or name.lower().endswith(self.types)


OWN = (
    Folder("Movies", "Movies", (".mp4", ".mkv", ".avi", ".mov", ".m4v", ".webm", ".mpg", ".mpeg", ".ts", ".m2ts", ".wmv", ".flv", ".ogv", ".3gp", ".srt", ".sub", ".ass", ".vtt"), "Films and videos, with their subtitles"),
    Folder("Music", "Music", (".mp3", ".flac", ".ogg", ".oga", ".opus", ".m4a", ".aac", ".wav", ".wma", ".aif", ".aiff", ".m3u", ".m3u8", ".jpg", ".jpeg", ".png"), "Songs and albums, with their covers"),
    Folder("Pictures", "Pictures", PICTURES, "Photos and pictures"),
)


@dataclass
class Parcel:
    """A file that somebody is sending."""
    id: str
    hidden: Path
    target: Path
    size: int
    have: int
    how: str                # "" for a new file, "replace", or "both" to keep an older one with the same name
    who: str
    turn: int = 0           # counts the pieces, so that nobody can send one again
    used: float = 0.0
    line: object = None     # the connection that brings a piece right now
    lock: threading.Lock = field(default_factory=threading.Lock)


# -- what apps may ask for ------------------------------------------------------------------
def _is_words(value, most):
    return isinstance(value, str) and 0 < len(value) <= most and value.isprintable() and value == value.strip()


def _is_path(value):
    parts = value.split("/") if isinstance(value, str) else []
    return 0 < len(parts) < DEEP and all(PART.fullmatch(part) and not RESERVED.fullmatch(part) for part in parts)


def read_folders(value):
    """The folders in a pi-home.json. ValueError if one of them makes no sense."""
    if not isinstance(value, list) or len(value) > FOLDERS or not all(isinstance(one, dict) for one in value):
        raise ValueError("the folders have to be a list of objects")
    found = []
    for one in value:
        path, title, types, about = one.get("path"), one.get("title"), one.get("types", []), one.get("about", "")
        if not _is_path(path):
            raise ValueError("the path of a folder has to be like Games/NES")
        if not _is_words(title, 40) or not (about == "" or _is_words(about, 80)):
            raise ValueError("a folder needs a short title, and what it is about has to be one short line")
        if not isinstance(types, list) or len(types) > KINDS or not all(isinstance(kind, str) and KIND.fullmatch(kind.lower()) for kind in types):
            raise ValueError("the types of a folder have to be a list like .nes and .zip")
        found.append(Folder(path, title, tuple(kind.lower() for kind in types), about))
    return tuple(found)


def together(apps):
    """Those of Pi Home and of all apps. If two name the same one, it takes what both of them want.

    What an app says about its films is better than the words of Pi Home, because it knows what it can play."""
    found, told = {folder.path: folder for folder in OWN}, set()
    for folder in (folder for app in apps for folder in app.folders):
        old = found.get(folder.path)
        if old is None:
            found[folder.path] = folder
        else:
            types = tuple(dict.fromkeys((*old.types, *folder.types))) if old.types and folder.types else ()
            found[folder.path] = replace(old, types=types, about=folder.about if folder.about and folder.path not in told else old.about)
        if folder.about:
            told.add(folder.path)
    return found


# -- names ----------------------------------------------------------------------------------
def safe(name):
    """A name as it can be on every computer in the network, whatever somebody sends."""
    name = "".join(" " if letter.isspace() else letter for letter in unicodedata.normalize("NFC", name))
    name = "".join("_" if letter in FORBIDDEN else letter for letter in name if letter.isprintable())
    name = " ".join(name.split()).strip(". ")
    if RESERVED.fullmatch(name):
        name = f"_{name}"
    end = Path(name).suffix if len(Path(name).suffix) <= 12 else ""
    stem = name.removesuffix(end)
    while len((stem + end).encode()) > LONG:
        stem = stem[:-1]
    return (stem.rstrip(". ") + end) or "file"


def _parts(text):
    """The parts of a path that somebody sends. Refused if it could lead anywhere else."""
    parts = text.split("/") if isinstance(text, str) else []
    if not parts or len(parts) > 3 * DEEP or any(not part or part.startswith(".") or "\0" in part or os.sep in part or os.altsep and os.altsep in part for part in parts):
        raise Refused("There is no such folder.")
    return parts


def is_link(facts):
    """Whether ``os.lstat`` has found a link. Windows has a second kind of them for folders."""
    return stat.S_ISLNK(facts.st_mode) or getattr(facts, "st_reparse_tag", 0) == 0xA0000003


def is_folder(path):
    """Whether this is a folder itself, and not a link to one."""
    try:
        facts = os.lstat(path)
        return stat.S_ISDIR(facts.st_mode) and not is_link(facts)
    except (OSError, ValueError):
        return False


def words(size):
    return f"{size / 1e9:.1f} GB" if size >= 1e9 else f"{size / 1e6:.0f} MB" if size >= 1e6 else f"{max(0, size) / 1e3:.0f} KB"


def _hidden(name, size, modified):
    """The name until a file is complete. The same file gets the same one again, and so it goes on."""
    check = hashlib.sha256(f"{size} {modified} {name}".encode("utf-8", "surrogatepass")).hexdigest()[:16]
    return f".pi-home-{check}-{size}-{name}.part"


def ending(name):
    """".mkv" of "Film.mkv", or nothing. What comes behind the point in "Mr. Nobody" is no ending."""
    end = Path(name).suffix
    return end if KIND.fullmatch(end.lower()) else ""


def _wish(name):
    """The name that somebody has typed, as it can be."""
    if not isinstance(name, str) or not 0 < len(name) <= 2_000 or not name.strip(". \t\n"):
        raise Refused("Please type a name.")
    return safe(name)


def _another(target, number):
    """"Film (2).mkv"."""
    return target if number < 2 else target.with_name(f"{target.name.removesuffix(target.suffix)} ({number}){target.suffix}")


class Files:
    """``place``: the folder. Everything here may be called by any thread."""

    def __init__(self, place=None):
        self.place = Path(place or os.environ.get("PI_HOME_FILES") or Path.home() / "Files")
        self.folders, self.playing = {}, ""         # playing: the app that is on
        self._lock, self._parcels, self._done, self._counts = threading.Lock(), OrderedDict(), OrderedDict(), {}
        self._tidied = None

    # -- folders ---------------------------------------------------------------------------
    def prepare(self, apps):
        """Make the folders that are missing."""
        self.folders = together(apps)
        for path in self.folders:
            try:
                self._make(self.place, path.split("/"))
            except (OSError, Refused) as error:
                log.warning("there is no folder for %s: %s", path, error)

    def _make(self, path, parts):
        path.mkdir(parents=True, exist_ok=True)     # ~/Files itself may be a link to another disk
        for part in parts:
            path = path / part
            if not is_folder(path):
                try:
                    path.mkdir()
                except FileExistsError:
                    raise Refused(f"{part} is not a folder.") from None
        return path

    def find(self, text, *, anywhere=False):
        """(folder of an app, where it is) for a path such as "Music/Some Album". With ``anywhere`` it need not be in one of an app, and "" is the folder with all of them."""
        parts = _parts(text) if text or not anywhere else []
        known = next((self.folders[path] for path in ("/".join(parts[:count]) for count in range(len(parts), 0, -1)) if path in self.folders), None)
        if known is None and not anywhere:
            raise Refused("There is no such folder.")
        path = self.place
        for part in parts:
            path = path / part
            if not is_folder(path):
                raise Refused(GONE)
        return known, path

    def count(self, folder):
        """How many things are in it. The disk is only asked if something has changed."""
        path = self.place / folder.path
        try:
            seen = os.stat(path).st_mtime_ns
            if self._counts.get(folder.path, (0, 0))[0] != seen:
                with os.scandir(path) as entries:
                    self._counts[folder.path] = seen, sum(not entry.name.startswith(".") for entry in entries)
        except OSError:
            return 0
        return self._counts[folder.path][1]

    def look(self, text):
        """What is in a folder, for a page."""
        _, path = self.find(text)
        inside, files, waiting = [], [], []
        try:
            with os.scandir(path) as entries:
                for entry in entries:
                    if HIDDEN.fullmatch(entry.name):
                        waiting.append(entry.name)
                    elif not entry.name.startswith(".") and entry.is_dir(follow_symlinks=False):
                        inside.append(entry.name)
                    elif not entry.name.startswith(".") and entry.is_file(follow_symlinks=False):
                        files.append(entry.name)
        except OSError:
            raise Refused(GONE) from None
        inside.sort(key=str.casefold)
        files.sort(key=str.casefold)
        shown = files[:MOST]
        return {
            "folders": inside[:MOST], "files": [{"name": name, "size": _size(path / name)} for name in shown], "more": len(files) - len(shown) + max(0, len(inside) - MOST),
            "waiting": [one for one in map(lambda name: self._waiting(path / name), sorted(waiting)) if one],
        }

    @staticmethod
    def expired():
        """What has not changed since this moment waits no longer for its rest."""
        return time.time() - KEEP

    def expire(self, path):
        """Remove a file that is not complete if it has waited for too long. Returns whether it has gone."""
        return HIDDEN.fullmatch(path.name) is not None and self._waiting(path) is None and not os.path.lexists(path)

    def _waiting(self, path):
        """A file that is not complete, or None if it has waited for too long."""
        try:
            facts = os.lstat(path)
            if time.time() - facts.st_mtime > KEEP and not self._is_active(path):
                path.unlink()
                return None
        except OSError:
            return None
        _, size, name = HIDDEN.fullmatch(path.name).groups()
        return {"name": name, "id": path.name, "size": int(size), "have": facts.st_size, "now": self._is_active(path)}

    # -- what is there already -------------------------------------------------------------------
    def open(self, text, name):
        """A file for somebody who wants to have it on another device."""
        _, path = self.find(text)
        if not isinstance(name, str) or len(_parts(name)) != 1:
            raise Refused(MISSING)
        try:
            file = open(os.open(path / name, _READ), "rb", buffering=0)
        except OSError as error:
            raise Refused(MISSING if isinstance(error, FileNotFoundError) else "The Raspberry Pi cannot read this file.") from error
        if not stat.S_ISREG(os.fstat(file.fileno()).st_mode):
            file.close()
            raise Refused(MISSING)
        return file

    def make(self, text, name):
        """A new folder. Returns its name."""
        _, path = self.find(text)
        name = _wish(name)
        if text.count("/") + 2 > 2 * DEEP:
            raise Refused("These folders are too deep.")
        try:
            (path / name).mkdir()
            _sync(path)
        except FileExistsError:
            raise Refused(TAKEN.format(name)) from None
        except OSError as error:
            log.warning("cannot make %s: %s", path / name, error)
            raise Refused("The folder could not be made.") from error
        return name

    def rename(self, text, name, new):
        """Another name for a file or a folder. The end of a file, such as ".mkv", says what it is, so it stays. Returns the new name."""
        folder, path = self.find(text)
        if not isinstance(name, str) or len(_parts(name)) != 1 or not os.path.lexists(path / name):
            raise Refused(MISSING)
        self._ours(text, name)
        old, end = path / name, "" if is_folder(path / name) else ending(name)
        new = _wish(new)
        new = safe(new if end and new.lower().endswith(end.lower()) else new + end)
        with self._lock:
            if any(old in parcel.hidden.parents for parcel in self._parcels.values()):
                raise Refused("Files are still arriving in this folder.")
            if new == name:
                return new
            if os.path.lexists(path / new) and not (new.lower() == name.lower() and os.path.samefile(old, path / new)):
                raise Refused(TAKEN.format(new))
            try:
                old.rename(path / new)
                _sync(path)
            except OSError as error:
                log.warning("cannot rename %s: %s", old, error)
                raise Refused(f"{name} could not get another name.") from error
        return new

    def _ours(self, text, name):
        """What apps have named stays."""
        full = f"{text}/{name}" if text else name
        if any(known == full or known.startswith(f"{full}/") for known in self.folders):
            raise Refused("This folder belongs to an app. You can change what is in it.")

    def delete(self, text, name, *, anywhere=False):
        """A file, or a folder with everything in it. ``anywhere``: as in ``find``."""
        _, path = self.find(text, anywhere=anywhere)
        if not isinstance(name, str) or name.startswith(".") and not HIDDEN.fullmatch(name) or len(_parts(name.lstrip("."))) != 1:
            raise Refused(MISSING)
        self._ours(text, name)
        target = path / name
        self._forget(target)
        try:
            if is_folder(target):
                shutil.rmtree(target)
            else:
                target.unlink()
        except FileNotFoundError:
            pass    # somebody else was faster
        except OSError as error:
            log.warning("cannot delete %s: %s", target, error)
            raise Refused(f"{name} could not be deleted.") from error

    # -- space -----------------------------------------------------------------------------------
    def room(self):
        """Bytes that people can still use. What is on its way counts already."""
        try:
            free = shutil.disk_usage(self.place).free
        except OSError:
            return 0
        now = time.monotonic()
        with self._lock:
            coming = sum(parcel.size - parcel.have for parcel in self._parcels.values() if now - parcel.used < RECENT)
        return max(0, free - SPARE - coming)

    def tidy(self):
        """Remove what nobody has finished. This goes through all folders, so it happens once a day at most."""
        if self._tidied is not None and time.monotonic() - self._tidied < 86_400:
            return
        self._tidied = time.monotonic()
        for folder, _, names in os.walk(self.place):
            for name in names:
                if name.startswith(".pi-home-") and HIDDEN.fullmatch(name):
                    self._waiting(Path(folder) / name)

    # -- before something comes -----------------------------------------------------------------
    def check(self, text, names):
        """What would happen to these files: how they are called here, whether they belong here, and whether there is one already."""
        folder, path = self.find(text)
        found = []
        for name in names:
            parts = self._names(name)
            found.append({"name": "/".join(parts), "fits": folder.takes(parts[-1]), "there": os.path.lexists(path.joinpath(*parts))})
        return found

    @staticmethod
    def _names(name):
        """"Album/Song.mp3" as safe names. Folders come from a computer that sends a whole one."""
        if not isinstance(name, str) or not 0 < len(name) <= 2_000:
            raise Refused("This file has no name.")
        parts = [safe(part) for part in name.replace("\\", "/").split("/") if part.strip(". ")]
        if not parts or len(parts) > DEEP:
            raise Refused("These folders are too deep.")
        return parts

    def begin(self, text, name, size, modified, how="", who=""):
        """Get ready for a file. Tells how much of it is here already. Calling this again goes on with it."""
        folder, path = self.find(text)
        parts = self._names(name)
        if type(size) is not int or not 0 <= size <= LARGEST or type(modified) is not int or how not in ("", "replace", "both"):
            raise Refused("That is not possible.")
        if not folder.takes(parts[-1]):
            raise Refused(f"{parts[-1]} does not belong here. {folder.title} takes {' '.join(folder.types)}")
        target = path.joinpath(*parts)
        hidden = target.with_name(_hidden(parts[-1], size, modified))
        done = self._done.get(hidden)
        if done and done[1] == (who, how) and time.monotonic() - done[2] < 10 * RECENT and _size(done[0]) == size:     # only the answer was lost
            return {"done": True, "name": done[0].name}
        if os.path.lexists(target) and (not how or how == "replace" and is_folder(target)):
            return {"there": True, "name": "/".join(parts)}
        have = _size(hidden) if self._take_over(hidden, who) else max(0, _size(hidden) - BACK)
        if have > size:
            have = 0
        if size - have > self.room():
            raise Refused(FULL.format(words(self.room())))
        try:
            self._make(path, parts[:-1])
            with open(os.open(hidden, _WRITE | os.O_CREAT, 0o644), "wb") as file:
                file.truncate(have)
        except OSError as error:
            log.warning("cannot write %s: %s", hidden, error)
            raise Refused(_why(error)) from error
        parcel = Parcel(secrets.token_hex(8), hidden, target, size, have, how, who, used=time.monotonic())
        with self._lock:
            self._parcels[parcel.id] = parcel
            while len(self._parcels) > 40:
                self._parcels.popitem(last=False)
        if have == size:
            with parcel.lock:
                return {"done": True, "name": self._finish(parcel)}
        return {"id": parcel.id, "have": have, "name": "/".join(parts)}

    def _is_active(self, hidden):
        now = time.monotonic()
        with self._lock:
            return any(parcel.hidden == hidden and now - parcel.used < RECENT for parcel in self._parcels.values())

    def _take_over(self, hidden, who):
        """The same phone tries again after it has lost its connection. The old one has to end first. Whether there was one."""
        now = time.monotonic()
        with self._lock:
            old = [parcel for parcel in self._parcels.values() if parcel.hidden == hidden]
        for parcel in old:
            if parcel.who != who and now - parcel.used < RECENT:
                raise Refused("Somebody else is sending this file right now.")
        for parcel in old:
            self._drop(parcel)
        return bool(old)

    def _forget(self, path):
        """Nobody goes on with a file that is deleted, or that is in a folder that is."""
        with self._lock:
            old = [parcel for parcel in self._parcels.values() if parcel.hidden == path or path in parcel.hidden.parents]
        for parcel in old:
            self._drop(parcel)

    def _drop(self, parcel):
        with self._lock:
            self._parcels.pop(parcel.id, None)
        self._quiet(parcel)

    @staticmethod
    def _quiet(parcel):
        line = parcel.line
        if line is not None:
            line()      # the thread that waits for more bytes ends now
        if parcel.lock.acquire(timeout=5):
            parcel.lock.release()

    def rest(self, number):
        """Somebody has stopped it. What is here waits, but takes no space from others any more."""
        with self._lock:
            parcel = self._parcels.get(number)
        if parcel is not None:
            self._quiet(parcel)
            parcel.used = -RECENT

    # -- a piece ---------------------------------------------------------------------------------------
    def write(self, number, at, turn, length, check, read, stop=None):
        """Put the next ``length`` bytes into a file. ``check`` is their CRC-32, ``read`` fills a buffer, and ``stop`` ends the connection."""
        with self._lock:
            parcel = self._parcels.get(number) if isinstance(number, str) else None
        if parcel is None:
            raise Refused(LOST)
        if not parcel.lock.acquire(blocking=False):
            raise Refused("One piece after the other, please.")
        try:
            if type(at) is not int or type(turn) is not int or at != parcel.have or turn <= parcel.turn or not 0 < length <= parcel.size - at:
                raise Refused("This piece does not fit.")
            parcel.turn, parcel.used, parcel.line = turn, time.monotonic(), stop
            if shutil.disk_usage(self.place).free - length < SPARE:
                raise Refused(FULL.format(words(self.room())))
            self._receive(parcel, length, check, read)
            return {"have": parcel.have, "done": True, "name": self._finish(parcel)} if parcel.have == parcel.size else {"have": parcel.have}
        except TimeoutError:
            raise Refused("The connection is too slow.") from None
        except OSError as error:
            log.warning("cannot write %s: %s", parcel.hidden, error)
            raise Refused(_why(error)) from error
        finally:
            parcel.line = None
            parcel.lock.release()

    def _receive(self, parcel, length, check, read):
        room, at, found, flushed = memoryview(bytearray(min(CHUNK, length))), parcel.have, 0, parcel.have
        with open(os.open(parcel.hidden, _WRITE), "wb", buffering=0) as file:
            file.seek(at)
            try:
                while length:
                    count = _some(read, room[:min(CHUNK, length)])
                    _write_all(file, room[:count])
                    found = zlib.crc32(room[:count], found)
                    length -= count
                    parcel.have += count
                    parcel.used = time.monotonic()
                    if parcel.have - flushed >= FLUSH or not length:
                        relieve(file.fileno(), parcel.have)
                        flushed = parcel.have
                if found != check:
                    raise Refused("This piece was damaged on its way.")
            except BaseException:
                parcel.have = at    # it comes once more
                file.truncate(at)
                raise

    def _finish(self, parcel):
        """Give a complete file its name. Returns it, because there may be another one with the same name by now."""
        try:
            with open(os.open(parcel.hidden, _WRITE), "wb") as file:
                os.fsync(file.fileno())
            target = _put(parcel.hidden, parcel.target, parcel.how)
            _sync(target.parent)
        except OSError as error:
            log.warning("cannot finish %s: %s", parcel.target, error)
            raise Refused(_why(error)) from error
        with self._lock:
            self._parcels.pop(parcel.id, None)
            self._done[parcel.hidden] = target, (parcel.who, parcel.how), time.monotonic()
            while len(self._done) > 40:
                self._done.popitem(last=False)
        log.info("%s has arrived", target)
        return target.name

    # -- for the display ---------------------------------------------------------------------------------
    def coming(self):
        """(name, share) of the file that somebody is sending right now, or None."""
        now = time.monotonic()
        with self._lock:
            newest = max(self._parcels.values(), key=lambda parcel: parcel.used, default=None)
        return (newest.target.name, newest.have / max(1, newest.size)) if newest is not None and now - newest.used < 5 else None


# -- the disk -------------------------------------------------------------------------------------
_READ = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_CLOEXEC", 0) | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_BINARY", 0)
_WRITE = os.O_WRONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_CLOEXEC", 0) | getattr(os, "O_BINARY", 0)


def _size(path):
    try:
        facts = os.lstat(path)
        return facts.st_size if stat.S_ISREG(facts.st_mode) else 0
    except OSError:
        return 0


def _why(error):
    if error.errno in (errno.ENOSPC, errno.EDQUOT):
        return "The SD card of the Raspberry Pi is full."
    if isinstance(error, FileNotFoundError):
        return GONE
    return "The Raspberry Pi cannot write this file."


def _some(read, room):
    """The next bytes from the network, and how many there were."""
    try:
        count = read(room)
    except TimeoutError:
        raise
    except OSError:
        count = 0
    if not count:
        raise Refused("The connection was lost.")
    return count


def _write_all(file, data):
    while data:
        data = data[file.write(data):]


def relieve(number, at):
    """The disk starts to write now, and what it has written leaves the memory.

    Otherwise Linux collects up to a fifth of the memory first, and then everything waits
    for the SD card. This does not wait for anything."""
    if hasattr(os, "posix_fadvise"):
        start = max(0, at - 4 * FLUSH)
        os.posix_fadvise(number, start, at - start, os.POSIX_FADV_DONTNEED)


def _sync(folder):
    """So that also the new name is still there after a power cut."""
    if os.name == "posix":
        number = os.open(folder, os.O_RDONLY)
        try:
            os.fsync(number)
        finally:
            os.close(number)


def _put(hidden, target, how):
    """The real name for a complete file. Never the one of another file, unless somebody wants to replace that."""
    if how == "replace" and not is_folder(target):
        os.replace(hidden, target)
        return target
    for number in range(1, 1_000):
        name = _another(target, number)
        try:
            os.link(hidden, name)       # this fails if there is such a file, also if it has come this very moment
        except FileExistsError:
            continue
        except OSError:                 # a disk without links, such as one from a camera
            if os.path.lexists(name):
                continue
            os.rename(hidden, name)
            return name
        os.unlink(hidden)
        return name
    raise FileExistsError(errno.EEXIST, "too many files with the same name", str(target))
