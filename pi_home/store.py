"""The Pi Store: a list of apps in the internet, and getting, updating and removing them.

The list is one file, ``catalog.json`` of https://github.com/RandyNorthrup/pi-store.
For each app it names the place of its code and the exact commit that has been
tested. Git gets that commit and nothing else, and its name is also its checksum:
whatever arrives is what the list means.

A new version is put together in a folder of its own. Only when it is complete does
it change places with the old one, so a lost connection or a power cut never leaves
half an app behind. What an app remembers is in other places and stays.

An update only brings what has changed since the version that is here. Before anything is
downloaded there has to be room for all of it: the old version, the new one beside it, and
the packages of Raspberry Pi OS that it needs, both as they come and installed.

All of this happens in one thread. Others read ``now`` and call ``look``, ``weigh``, ``get``,
``remove`` and ``holds``. By hand, without the home screen:

    python3 -m pi_home.store --update           the newest version of everything
    python3 -m pi_home.store --get pi-motion-studio
"""

import argparse
from collections import deque
import contextlib
import ctypes
from dataclasses import dataclass, field, replace
import errno
import http.client
import json
import logging
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request

from . import apps, disk, packages as debian
from .files import words as amount
from .packages import missing
from .scales import Scales

if os.name == "posix":
    import fcntl

log = logging.getLogger(__name__)

CATALOG = "https://raw.githubusercontent.com/RandyNorthrup/pi-store/main/catalog.json"
HOME = Path(__file__).resolve().parent.parent       # the folder of Pi Home itself
SELF = "pi-home"                                    # and its name in the list
CACHE = Path.home() / ".cache" / "pi_home" / "store"
HELPER = "/usr/local/lib/pi-home/get-packages"      # the only thing that may install packages. install.sh puts it there
WORK, MARK = ".pi-store", "pi-store.json"           # the folder for what is not complete yet, and a note in .git about what is
FORMAT = 1                                          # of the list. A later one may mean something else
ID = re.compile(r"[a-z0-9][a-z0-9-]{0,63}")
CODE = re.compile(r"https://github\.com/[\w-][\w.-]*/[\w-][\w.-]*")
COMMIT, VERSION = re.compile(r"[0-9a-f]{40}"), re.compile(r"\d{1,4}(\.\d{1,4}){1,3}")
UNUSED = r"[\\/](\.git|tests|scripts|docs)[\\/]"      # what an app does not need while it runs
CACHES = "__pycache__", "*.pyc", ".pytest_cache", ".mypy_cache", ".ruff_cache"    # nobody misses these
WAYS = "https"                                      # how Git may get something
LIST_MOST, COVER_MOST = 1_000_000, 3_000_000        # bytes
MOST = 2 ** 40                                      # a number that is larger makes no sense, as a size or as a time
EVERY, FRESH = 6 * 3600.0, 600.0                    # seconds between two looks at the list, and after which it is not new any more
AGAIN, AT_MOST = 30.0, 3600.0                       # seconds after a look that failed. Doubles each time, up to the second
PAUSES = 1.0, 3.0, 0                                # seconds. GitHub often has a problem with the first question, and none with the next one
SLOW = 1800                                         # seconds that packages may take on an old Raspberry Pi
SPARE = 300_000_000                                 # bytes that stay free
OFFLINE = "The Pi Store cannot be reached. Is this Raspberry Pi in the internet?"
OWN = "{} has not come from the Pi Store, or somebody has changed it here. So it stays as it is. Uninstall it first to get the one of the store."
BUSY = "The Pi Store has a problem right now. Please try it again later."
FULL = "There is not enough space on the SD card for {}."
RAW = "https://raw.githubusercontent.com/"          # where GitHub shows a single file of an app
FILES = "https://api.github.com/repos/"             # and where it does the same, with other computers. Only for 60 files an hour, so it is the second choice
INSTALLER = "sudo pi-home/scripts/install.sh"


class Trouble(Exception):
    """The text is for the person in front of the display. ``lacking``: how many bytes are missing on the card, if it is about that."""

    def __init__(self, text, lacking=0):
        super().__init__(text)
        self.lacking = lacking


class Stuck(Trouble):
    """The connection is gone, or the card is full. It makes no sense to try it in another way at once."""


class Same(Exception):
    """A file in the internet is as it was the last time."""


@dataclass(frozen=True)
class Offer:
    """An app in the list."""
    id: str
    name: str
    code: str
    version: str
    commit: str
    date: int               # of the commit
    size: int = 0           # bytes
    about: str = ""
    more: str = ""
    needs: str = ""
    cover: str = ""         # its address
    download: int = 0       # bytes that come over the network. 0: the list does not say
    packages: tuple | None = None       # of Raspberry Pi OS. None: the list does not say


@dataclass(frozen=True)
class Mine:
    """What is installed."""
    id: str
    name: str
    folder: Path
    kind: str = "own"       # "store" for what comes from here, "clone" for a copy that Git has made, "own" for everything else
    commit: str = ""
    date: int = 0
    version: str = ""       # "" if nobody knows
    data: tuple = ()        # where it keeps what it remembers
    origin: str = ""        # where Git has got it, as _place writes it


@dataclass(frozen=True)
class Cost:
    """What it takes to get an app, or a new version of it."""
    download: int           # bytes
    after: int              # how much more room is taken afterwards. Below zero: less
    needed: int             # room that has to be free for all of the way
    lacking: int = 0        # how much of that is not
    update: bool = False
    packages: int = 0       # how many of Raspberry Pi OS come with it
    sure: bool = True       # False: nobody knows how large those are

    def words(self):
        """For people who think about it."""
        about = "up to" if self.update else "about"
        room = f"then takes about {amount(self.after)} on the card" if not self.update else f"then takes about {amount(abs(self.after))} {'more' if self.after > 0 else 'less'} than before" if abs(self.after) > 1e6 else "then takes as much room as before"
        more = "" if not self.packages else ", with what it needs from Raspberry Pi OS" if self.sure else ". How much room its packages of Raspberry Pi OS need is not known yet"
        return f"Downloads {about} {amount(self.download)}, and {room}{more}."

    def shortage(self, name):
        return f"{FULL.format(name)} {amount(self.lacking)} are missing."


@dataclass(frozen=True)
class Now:
    offers: tuple = ()
    mine: dict = field(default_factory=dict)        # id: Mine, with Pi Home itself
    updates: tuple = ()     # ids
    checked: float = 0.0    # time.time() of the last look that worked
    failed: bool = False    # whether there was one after that which did not
    looking: bool = False
    waiting: tuple = ()     # ids of what is to be done, the first one right now
    doing: str = ""         # in words
    share: float = -1.0     # how much of it is done. Below zero: nobody knows
    note: str = ""          # how the last thing went, until the display has told it
    last: str = ""          # the same, for pages on phones. It stays
    good: bool = True
    changes: int = 0        # grows whenever an app has come, gone or changed
    restart: bool = False   # Pi Home has a new version of itself
    lacking: int = 0        # bytes that were missing on the card for the last thing
    costs: dict = field(default_factory=dict)       # id: Cost, for those that somebody has asked about with ``weigh``
    goes: dict = field(default_factory=dict)        # id: (packages, bytes) that go with an installed app

    def offer(self, number):
        return next((offer for offer in self.offers if offer.id == number), None)

    def comes_back(self, number):
        """Whether the store has the same app, so that somebody who uninstalls it can get it again."""
        offer, mine = self.offer(number), self.mine.get(number)
        return offer is not None and mine is not None and is_same(offer, mine)


# -- the list ------------------------------------------------------------------------------
def ways(address):
    """The addresses under which a file can be had, the best one first, each with what has to be said there."""
    file = re.fullmatch(rf"{re.escape(RAW)}([^/?#]+/[^/?#]+)/([^/?#]+)/([^?#]+)", address)
    return (address, {}), *([(f"{FILES}{file[1]}/contents/{file[3]}?ref={file[2]}", {"Accept": "application/vnd.github.raw+json"})] if file else [])


def load(address, most, tags=None):
    """Read a file from the internet. ``tags``: {address: the name that the server has given to the version that is here}. Same if that is still the newest one."""
    if not address.startswith("https://"):
        raise Trouble("The address of the Pi Store has to start with https://")
    for pause in PAUSES:
        problems = []
        for way, words in ways(address):
            try:
                return _load(way, words, most, tags)
            except (OSError, http.client.HTTPException, ValueError) as error:
                log.info("%s: %s", way, error)
                problems.append(error)
                if getattr(error, "code", 0) in (404, 410):
                    break       # it is really not there
        codes = [error.code for error in problems if isinstance(error, urllib.error.HTTPError)]
        if not pause or not any(code >= 500 for code in codes):     # noqa: PLR2004  from there on it is the server's fault, and may be over soon
            raise Trouble(BUSY if codes else OFFLINE) from problems[0]
        time.sleep(pause)
    raise Trouble(BUSY)


def _load(address, words, most, tags):
    """One try to read a file."""
    known = {"If-None-Match": tags[address]} if tags and tags.get(address) else {}
    request = urllib.request.Request(address, headers={"User-Agent": "Pi-Home", **words, **known})  # noqa: S310  it is https
    try:
        with urllib.request.urlopen(request, timeout=15) as answer:  # noqa: S310  # nosec B310
            data = answer.read(most + 1)
            tag = answer.headers.get("ETag") or "" if tags is not None else ""
    except urllib.error.HTTPError as error:
        if error.code == http.client.NOT_MODIFIED:
            raise Same from None
        raise
    if len(data) > most:
        raise Trouble("The Pi Store sends something that is too large.")
    if tags is not None:
        tags[address] = tag
    return data


def read_offer(data, base=""):
    """One app of the list, or ValueError."""
    if not isinstance(data, dict):
        raise ValueError("not an object")
    for name, form in ("id", ID), ("code", CODE), ("commit", COMMIT), ("version", VERSION):
        if not isinstance(data.get(name), str) or not form.fullmatch(data[name]):
            raise ValueError(f"no proper {name}")
    if not apps.text(data.get("name"), 40) or not all(type(number) is int and 0 <= number < MOST for number in (data.get("date"), data.get("size", 0), data.get("download", 0))):
        raise ValueError("no proper name, date or size")
    cover = data.get("cover", "")
    cover = f"{base}/{cover}" if isinstance(cover, str) and re.fullmatch(r"covers/[\w-]+\.jpg", cover) else ""
    return Offer(data["id"], apps.text(data["name"], 40), data["code"], data["version"], data["commit"], data["date"], data.get("size", 0),
                 apps.text(data.get("about"), 80), apps.text(data.get("more"), 600), apps.text(data.get("needs"), 160), cover, data.get("download", 0), read_packages(data.get("packages")))


def read_packages(names):
    """The packages that a list or an app names, or None if it does not name them properly."""
    return tuple(names) if isinstance(names, list) and all(isinstance(name, str) and apps.PACKAGE.fullmatch(name) for name in names) else None


def read_list(text, base=""):
    """All apps of a list, in its order. What makes no sense is left out."""
    try:
        data = json.loads(text)
        entries = data["apps"]
        if data["format"] != FORMAT:
            raise Trouble("The Pi Store needs a newer Pi Home. Its installer can update it.")
        if not isinstance(entries, list):
            raise TypeError
    except (ValueError, KeyError, TypeError, RecursionError) as error:
        raise Trouble("The list of the Pi Store cannot be read.") from error
    found = {}
    for entry in entries:
        try:
            offer = read_offer(entry, base)
            found.setdefault(offer.id, offer)
        except ValueError as error:
            log.warning("an app of the store is left out: %s", error)
    return tuple(found.values())


# -- Git -------------------------------------------------------------------------------------
STEP = re.compile(rb"(Receiving objects|Updating files):\s+(\d+)%")
QUIET = {
    "GIT_TERMINAL_PROMPT": "0", "GIT_OPTIONAL_LOCKS": "0",      # who only looks writes nothing, which would not be on the card yet when somebody pulls the plug
    "LC_ALL": "C", "GIT_CONFIG_COUNT": "4",
    "GIT_CONFIG_KEY_0": "core.hooksPath", "GIT_CONFIG_VALUE_0": os.devnull,
    "GIT_CONFIG_KEY_1": "core.autocrlf", "GIT_CONFIG_VALUE_1": "false",
    "GIT_CONFIG_KEY_2": "http.lowSpeedLimit", "GIT_CONFIG_VALUE_2": "500",      # bytes in a second. Less than that
    "GIT_CONFIG_KEY_3": "http.lowSpeedTime", "GIT_CONFIG_VALUE_3": "60",        # for a minute is no connection
}


def git(folder, *words, tell=None):
    """Run Git in a folder and return what it says. ``tell`` is called with shares between 0 and 1."""
    try:
        child = subprocess.Popen(["git", *words], cwd=folder, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,  # noqa: S607
                                 env={**os.environ, **QUIET, "GIT_ALLOW_PROTOCOL": WAYS})
    except OSError as error:
        raise Trouble(f"Git is missing here. Please run once: {INSTALLER}") from error
    said = bytearray()

    def listen():
        while piece := child.stderr.read1(4096):
            said.extend(piece)
            if tell and (steps := STEP.findall(said[-200:])):
                tell(int(steps[-1][1]) / 100)

    listener = threading.Thread(target=listen, daemon=True)
    with child:
        listener.start()
        answer = child.stdout.read()
        listener.join()
    if child.returncode:
        text = said.decode(errors="replace").strip()
        log.warning("git %s: %s", " ".join(words[:2]), text[-600:])
        if "No space left" in text:
            raise Stuck(FULL.format("this"))
        lost = any(words in text for words in ("unable to access", "Could not resolve", "early EOF", "RPC failed"))
        if lost and "returned error: " not in text:  # else GitHub is there, and has a problem itself
            raise Stuck("The connection to the internet was lost. Please try it again.")
        raise Trouble("It could not be downloaded. Please try it again later.")
    return answer.decode(errors="surrogateescape").strip()


def _place(address):
    """An address of Git in the one way in which the list writes it."""
    address = re.sub(r"^(ssh://)?(git@|https?://)(www\.)?github\.com[:/]", "https://github.com/", address.strip(), flags=re.IGNORECASE)
    return address.rstrip("/").removesuffix(".git").lower()


def examine(number, name, folder, data=()):
    """What is known about a folder with an app. "own" as soon as there is anything that would be lost if the folder went."""
    own = Mine(number, name, folder, data=data)
    if folder.is_symlink() or not (folder / ".git").is_dir():
        return own
    commit = version = ""
    try:
        mark = json.loads((folder / ".git" / MARK).read_text(encoding="utf-8"))
        if COMMIT.fullmatch(mark["commit"]) and VERSION.fullmatch(mark["version"]):
            commit, version = mark["commit"], mark["version"]
    except (OSError, ValueError, KeyError, TypeError, RecursionError):
        pass
    try:
        head, date = git(folder, "log", "-1", "--format=%H %ct").split()
        origin = _place(git(folder, "remote", "get-url", "origin"))
        # What is not saved, what is only put aside, and what is saved only here.
        if git(folder, "status", "--porcelain", "--untracked-files=normal") or git(folder, "stash", "list"):
            return own
        if git(folder, "rev-list", "--count", "HEAD", "--branches", "--not", "--remotes", *([commit] if commit else [])) != "0":
            return own
    except (Trouble, ValueError):
        return own
    found = replace(own, kind="clone", commit=head, date=int(date), origin=origin)
    return replace(found, kind="store", version=version) if head == commit else found


def is_same(offer, mine):
    """Whether something is a copy of what the store has. Not if somebody has changed it, or if it is another app with this name."""
    return mine.kind == "store" or mine.kind == "clone" and mine.origin == _place(offer.code)


def is_newer(offer, mine):
    """Whether the store has something better than what is here."""
    if not is_same(offer, mine) or offer.commit == mine.commit:
        return False
    return mine.kind == "store" or offer.date > mine.date


# -- getting and removing ----------------------------------------------------------------------
@contextlib.contextmanager
def alone(tell=lambda words, share: None, *, wait=True):
    """Only one program at a time may change apps. The installer does it as well. Yields False if another one is at it."""
    if os.name != "posix":
        yield True
        return
    CACHE.parent.mkdir(parents=True, exist_ok=True)
    with open(CACHE.parent / "store.lock", "w") as file:
        until = time.monotonic() + (SLOW if wait else 0)
        while True:
            try:
                fcntl.flock(file, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                if not wait:
                    yield False
                    return
                if time.monotonic() > until:
                    raise Trouble("Something else is being installed. Please try it again later.") from None
                tell("Waiting until something else is installed", -1.0)
                time.sleep(0.5)
        yield True  # closing the file lets the next one in


def _clear(path):
    """Delete a file or a folder, as much of it as possible. Returns whether everything is gone."""
    def force(_act, name, _error):
        """A folder may be locked, and Windows refuses to delete files that are read-only, as some of Git are."""
        name = Path(name)
        with contextlib.suppress(OSError):
            if name != path:    # what is around the whole belongs to somebody else
                name.parent.chmod(0o700)
            if name.is_dir() and not name.is_symlink():
                name.chmod(0o700)
                shutil.rmtree(name, ignore_errors=True)
            else:
                if os.name == "nt":  # elsewhere it does not matter, and the file may have a second name that stays
                    name.chmod(0o700)
                name.unlink()

    if path.is_dir() and not path.is_symlink():
        shutil.rmtree(path, **({"onexc": force} if sys.version_info >= (3, 12) else {"onerror": force}))
    else:
        with contextlib.suppress(OSError):
            path.unlink()
    return not os.path.lexists(path)


def _room(place, what):
    """An empty folder for something that is not complete: "new-", "old-" or "gone-" with something behind it."""
    (place / WORK).mkdir(parents=True, exist_ok=True)
    return Path(tempfile.mkdtemp(prefix=f"{what}-", dir=place / WORK))


def _sync():
    """After a power cut everything until here is really there."""
    if hasattr(os, "sync"):
        os.sync()


def _exchange(one, other):
    """Let two folders change places in a single step, so that there is no moment without either. Returns False where that is not possible."""
    if sys.platform != "linux":
        return False
    try:
        here, both = -100, 2    # AT_FDCWD and RENAME_EXCHANGE
        return ctypes.CDLL(None).renameat2(here, os.fsencode(one), here, os.fsencode(other), both) == 0
    except (AttributeError, OSError):
        return False


def _swap(fresh, target):
    """Put a complete folder into its place, or bring the old one back if that does not work. ``tidy`` then removes what is left."""
    _sync()
    if not os.path.lexists(target):
        fresh.rename(target)
    elif not _exchange(fresh, target):
        old = _room(target.parent, "old") / target.name
        target.rename(old)
        try:
            fresh.rename(target)
        except OSError:
            old.rename(target)
            raise
        try:
            old.parent.rename(old.parent.with_name(old.parent.name.replace("old", "gone", 1)))  # it never comes back
        except OSError as error:
            log.warning("%s is left: %s", old, error)
    _sync()


def _translate(folder, target):
    """Let Python translate an app right now, which it would do at the first start otherwise. On a Raspberry Pi 3 that takes up to five seconds, and the display is black that long. It runs nothing of the app.

    ``target``: where the folder will be. It happens before that, because half a translation, after a power cut, would keep an app from ever starting again."""
    calm = ["/usr/bin/nice", "-n", "10"] if sys.platform == "linux" else []
    try:
        subprocess.run([*calm, sys.executable, "-I", "-m", "compileall", "-q", "-x", UNUSED, "-s", str(folder), "-p", str(target), str(folder)], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False, timeout=SLOW)
    except (OSError, subprocess.TimeoutExpired) as error:
        log.info("%s is translated at its first start: %s", folder.name, error)


def _carry(old, fresh):
    """Files that Git has been told to ignore come along: they are somebody's own, for example settings in the folder of the app."""
    def link(source, target):
        if not os.path.lexists(target):
            try:
                os.link(source, target, follow_symlinks=False)
            except (OSError, NotImplementedError):
                shutil.copy2(source, target, follow_symlinks=False)
        return target

    for line in git(old, "status", "--porcelain", "--ignored", "-z").split("\0") if (old / ".git").is_dir() else ():
        name = Path(line[3:])
        if not line.startswith("!! ") or any(name.match(cache) for cache in CACHES):
            continue
        source, target = old / name, fresh / name
        target.parent.mkdir(parents=True, exist_ok=True)
        if not source.is_dir() or source.is_symlink():
            link(source, target)
        elif target.is_dir() or not os.path.lexists(target):
            shutil.copytree(source, target, symlinks=True, copy_function=link, ignore=shutil.ignore_patterns(*CACHES), dirs_exist_ok=True)


def tidy(place):
    """Empty the folder of the store. If a swap was not finished, for example because of a power cut, the old version comes back.
    Returns whether one has. Only for those who are ``alone``."""
    work, back = place / WORK, False
    if not work.is_dir():
        return back
    try:
        for old in work.glob("old-*/*"):
            if not os.path.lexists(place / old.name):
                old.rename(place / old.name)
                back = True
    except OSError as error:
        log.warning("an old version cannot come back: %s", error)
        return back
    if not _clear(work):
        log.warning("%s could not be cleaned up", work)
    return back


# -- how much room it takes -----------------------------------------------------------------------
def needs(offer):
    """The packages of an app that is not here yet. None if nobody can tell."""
    if offer.packages is not None or offer.id == SELF:
        return offer.packages or ()
    try:
        address = f"{offer.code.replace('https://github.com/', RAW, 1)}/{offer.commit}/{apps.MANIFEST}"
        return read_packages(json.loads(load(address, LIST_MOST)).get("packages", []))
    except (Trouble, ValueError, AttributeError, RecursionError) as error:
        log.info("%s: nobody knows which packages it needs: %s", offer.name, error)
        return None


def reckon(offer, old, names, place):
    """What an app costs. ``old``: how many bytes the version that is here takes. ``names``: its packages, or None. ``place``: the folder of the apps."""
    wanted = missing(names) if names else []
    extra = debian.cost(wanted) if names is not None else None
    sure, (come, stay) = extra is not None, extra or (0, 0)
    download = offer.download or offer.size
    needed = max(3 * offer.size, offer.size + 2 * download) + come + stay + SPARE      # Git keeps what it has got beside the files, and may have to put it together once more
    return Cost(download + come, offer.size + download - old + stay, needed, max(0, needed - _free(place)), old > 0, 1 if names is None else len(wanted), sure)


def _free(place):
    """Bytes on the disk of a folder that may not be there yet."""
    return shutil.disk_usage(next(folder for folder in (place, *place.parents) if folder.exists())).free


def get_packages(packages, name):
    wanted = missing(packages)
    if not wanted:
        return
    log.info("%s needs %s", name, ", ".join(wanted))
    try:
        answer = subprocess.run(["/usr/bin/sudo", "-n", HELPER, *wanted], capture_output=True, text=True, check=False, timeout=SLOW)
    except (OSError, subprocess.TimeoutExpired) as error:
        raise Trouble(f"{name} needs more programs, and getting them did not work. Please try it again later.") from error
    if answer.returncode:
        log.error("packages: %s", answer.stderr.strip()[-600:])
        if not Path(HELPER).exists() or "sudo:" in answer.stderr:
            raise Trouble(f"{name} needs more programs. Please run once: {INSTALLER}")
        raise Trouble(f"{name} needs more programs, and getting them did not work. Please try it again later.")


def fetch(offer, target, tell=lambda words, share: None, *, packages=True):
    """Get an app and put it into the folder ``target``."""
    def check():
        """Look at the folder itself, because what is known about it may be old."""
        if os.path.lexists(target) and not is_same(offer, examine(offer.id, offer.name, target)):
            raise Trouble(OWN.format(offer.name))

    try:
        with alone(tell):
            try:
                check()
                fresh = _room(target.parent, "new") / target.name
                _put_together(offer, fresh, target, tell, packages=packages)
                tell(f"Installing {offer.name}", -1.0)
                check()     # a download can take long
                _translate(fresh, target)
                git(fresh, "update-index", "-q", "--refresh")       # so that a look at it is quick from now on
                _carry(target, fresh)
                _swap(fresh, target)
            finally:
                tidy(target.parent)
    except PermissionError as error:
        log.warning("%s: %s", offer.name, error)
        raise Trouble(f"Pi Home may not write to {target.parent}.") from error
    except OSError as error:
        log.exception("%s could not be installed", offer.name)
        raise Trouble(FULL.format(offer.name) if error.errno == errno.ENOSPC else f"{offer.name} could not be installed.") from error


def _start(offer, fresh):
    fresh.mkdir()
    git(fresh, "init", "--quiet", "--initial-branch=main")
    git(fresh, "remote", "add", "origin", offer.code)


def _download(offer, fresh, tell):
    """Git gets this one commit, without the ones before it."""
    doing = f"Downloading {offer.name}"
    tell(doing, 0.0)
    git(fresh, "fetch", "--depth", "1", "--no-tags", "--progress", "origin", offer.commit, tell=lambda share: tell(doing, share * 0.9))
    git(fresh, "checkout", "--detach", "--progress", "FETCH_HEAD", tell=lambda share: tell(doing, 0.9 + share * 0.1))


def _download_changes(offer, old, fresh, tell):
    """The same, but Git takes from the version that is here whatever has not changed. Returns False if that does not work. Then all of it has to come."""
    theirs, ours, ref = old / ".git", fresh / ".git", "refs/pi-home/old"
    if old.is_symlink() or theirs.is_symlink() or not (theirs / "objects").is_dir():
        return False
    borrowed, ends = ours / "objects" / "info" / "alternates", ours / "shallow"
    try:
        commit = git(old, "rev-parse", "HEAD")
        borrowed.parent.mkdir(parents=True, exist_ok=True)
        borrowed.write_text(f"{(theirs / 'objects').resolve().as_posix()}\n", encoding="utf-8", newline="\n")
        if (theirs / "shallow").exists():
            shutil.copyfile(theirs / "shallow", ends)
        git(fresh, "update-ref", ref, commit)       # so that Git tells the server what is here
        _download(offer, fresh, tell)
        git(fresh, "update-ref", "-d", ref)
        # The old version goes in a moment. So now the new one gets everything that it needs, and nothing else.
        git(fresh, "-c", "pack.threads=1", "-c", "pack.windowMemory=32m", "repack", "-a", "-d", "-q")
        if ends.exists():
            ends.write_text("".join(f"{line}\n" for line in ends.read_text(encoding="ascii").split() if line == offer.commit), encoding="ascii", newline="\n")
        borrowed.unlink()
        git(fresh, "rev-list", "--objects", "--quiet", "HEAD")      # this fails if anything is missing
        return True
    except Stuck:
        raise
    except (Trouble, OSError, ValueError) as error:
        log.warning("%s has to come as a whole: %s", offer.name, error)
        return False


def _put_together(offer, fresh, old, tell, *, packages):
    _check_room(offer, reckon(offer, 1 if old.exists() else 0, (needs(offer) or ()) if packages else (), fresh.parent))
    _start(offer, fresh)
    if not old.exists() or not _download_changes(offer, old, fresh, tell):
        if old.exists():
            _clear(fresh.rename(fresh.with_name("first try")))
            _start(offer, fresh)
        _download(offer, fresh, tell)
    if git(fresh, "rev-parse", "HEAD") != offer.commit:
        raise Trouble(f"{offer.name} is not what the Pi Store has promised.")
    if offer.id == SELF:
        if not (fresh / "pi_home" / "__main__.py").is_file():
            raise Trouble("This version of Pi Home is not complete.")
    else:
        try:
            app = apps.read(fresh / apps.MANIFEST)
        except (OSError, ValueError) as error:
            log.error("%s: %s", offer.name, error)
            raise Trouble(f"{offer.name} has a mistake in this version. Please try it again later.") from error
        if packages:
            tell(f"Getting what {offer.name} needs", -1.0)
            if extra := debian.cost(app.packages):      # now it is known for sure what it needs, and the app itself is here
                _check_room(offer, Cost(0, 0, needed := sum(extra) + SPARE, max(0, needed - _free(fresh))))
            get_packages(app.packages, offer.name)
    exclude = fresh / ".git" / "info" / "exclude"        # what Python leaves behind is no change that somebody has made
    exclude.parent.mkdir(exist_ok=True)
    exclude.write_text("".join(f"{cache}\n" for cache in CACHES), encoding="utf-8")
    (fresh / ".git" / MARK).write_text(json.dumps({"version": offer.version, "commit": offer.commit}), encoding="utf-8")


def _check_room(offer, cost):
    if cost.lacking:
        raise Trouble(cost.shortage(offer.name), cost.lacking)


def kept(data):
    """The files and folders in which an app remembers something, as far as they exist."""
    return [path for path in (Path.home() / name for name in data) if path.exists()]


def losses(now, number):
    """What somebody should know before an app goes."""
    if now.mine[number].kind == "own":
        return "This copy has not come from the Pi Store, or somebody has changed it. What is in its folder is then gone for good."
    return "You can get it again in the Pi Store." if now.comes_back(number) else "It is not in the Pi Store, so it does not come back from there."


def farewell(goes):
    """What goes with an app, for the question before that. ``goes``: from Now."""
    names, size = goes or ((), 0)
    if not names:
        return ""
    some = names if len(names) < 4 else (*names[:2], f"{len(names) - 2} others")
    return f"What only this app needs from Raspberry Pi OS goes as well, {amount(size)}: {', '.join(some[:-1])}{' and ' if len(some) > 1 else ''}{some[-1]}."


def places(paths):
    """Files and folders in the home folder, in words."""
    return ", ".join(f"~/{path.relative_to(Path.home()).as_posix()}" for path in paths)


def delete(mine, *, data=False):
    """Uninstall an app, and if somebody wants that, everything that it remembers."""
    left = []
    try:
        with alone():
            mine.folder.rename(_room(mine.folder.parent, "gone") / mine.folder.name)    # at once, and not bit by bit
            left = [path for path in (kept(mine.data) if data else ()) if not _clear(path)]
            tidy(mine.folder.parent)
            _sync()
    except OSError as error:
        log.warning("%s could not be removed: %s", mine.folder, error)
        raise Trouble(f"{mine.name} could not be removed.") from error
    if left:
        log.warning("left: %s", ", ".join(map(str, left)))
        raise Trouble(f"{mine.name} is uninstalled, but its settings could not be deleted completely.")


# -- the thread -----------------------------------------------------------------------------------
def shelf(home=None):
    """Everything that is installed. Pi Home itself is the last one."""
    found = {app.id: examine(app.id, app.name, app.folder, app.data) for app in apps.find()}
    return {**found, SELF: examine(SELF, "Pi Home", home or HOME)}


class Store(threading.Thread):
    """``place``: the folder for new apps."""

    def __init__(self, place=None, *, home=None, address="", clock=time.monotonic):
        super().__init__(daemon=True, name="store")
        self.place, self.home = place or Path.home() / "apps", home or HOME
        self.address = address or os.environ.get("PI_HOME_STORE") or CATALOG
        self.now, self.playing = Now(), ""          # playing: the app that is on. It gets the whole Raspberry Pi
        self._clock, self._orders, self._wake, self._over = clock, deque(), threading.Event(), False
        self._lock, self._next, self._looked = threading.Lock(), 0.0, -1e9
        self._wait, self._aloud = AGAIN, False      # aloud: somebody waits for the answer
        self._lacking = False                       # a picture did not come, so look again soon
        self._stale = False                         # what is installed may be different now
        self._asked, self._weighed = deque(), {}    # apps whose cost somebody wants to know, and when that was found out

    # -- for other threads ---------------------------------------------------------------------
    def look(self, *, now=False):
        """Somebody looks at the store. ``now``: and wants to know the newest."""
        if now or self._clock() - self._looked > FRESH:
            self._looked, self._next, self._aloud = self._clock(), 0.0, True
            self._wake.set()

    def get(self, *numbers):
        """Install apps, or update them."""
        for number in numbers:
            self._order(number, self._get, number)

    def weigh(self, *numbers, going=False):
        """Find out what it costs to get or to update apps, for ``costs``. ``going``: which packages go with them instead, for ``goes``. What is known already stays for a while."""
        for number in numbers:
            key = number, going
            if key not in self._asked and self._clock() - self._weighed.get(key, -1e9) > FRESH:
                self._asked.append(key)
                self._wake.set()

    def remove(self, number, *, data=False, packages=False):
        """``data``: and what it remembers. ``packages``: and what only this app needs from Raspberry Pi OS."""
        self._order(number, self._remove, number, data, packages)

    def holds(self, number):
        """Whether something is to be done with an app, so that it cannot start right now."""
        return number in self.now.waiting

    def play(self, number):
        """An app starts, so nobody may change it from now on until ``rest``. Returns False if something is just being done with it."""
        with self._lock:
            if number in self.now.waiting:
                return False
            self.playing = number
            return True

    def rest(self):
        """The app has ended. It may have changed itself, or somebody has put another one there meanwhile."""
        self.playing, self._stale = "", True
        self._wake.set()

    def _order(self, number, act, *words):
        with self._lock:
            if number == self.playing:
                # For a phone. The display belongs to the app.
                self.now = replace(self.now, note="", last="This app is on right now. Please end it first.", good=False)
            elif number not in self.now.waiting:
                self._orders.append((act, words))
                self.now = replace(self.now, waiting=(*self.now.waiting, number), note="", lacking=0)
        self._wake.set()

    def _say(self, **facts):
        with self._lock:
            self.now = replace(self.now, **facts, **({"last": facts["note"]} if facts.get("note") else {}))

    def forget_note(self):
        self._say(note="")

    def close(self):
        self._over = True
        self._wake.set()

    # -- the thread -------------------------------------------------------------------------------
    def run(self):
        self.begin()
        while not self._over:
            self.step()
            self._wake.wait(5.0 if not self._orders and not self._asked else 0.0)
            self._wake.clear()

    def sweep(self):
        """Remove what an interrupted download has left. Any thread may call this."""
        try:
            with alone(wait=False) as first:    # else somebody else is just putting something together there
                if first and any([tidy(place) for place in self.rooms]):
                    self._say(changes=self.now.changes + 1)
        except OSError as error:
            log.warning("cannot clean up: %s", error)

    @property
    def rooms(self):
        """The folders in which something is put together."""
        return {self.place, self.home.parent}

    def begin(self):
        """What is known without the internet."""
        self.sweep()
        try:
            text = (CACHE / "catalog.json").read_bytes()
            self._say(offers=read_list(text, self.address.rpartition("/")[0]))
        except (OSError, Trouble):
            pass
        self._count()

    def step(self):
        if self._stale and not self.playing:
            self._stale = False
            self._try(self._count, aloud=False)
        if self._orders:
            act, words = self._orders.popleft()
            self._try(act, *words)
            with self._lock:
                self.now = replace(self.now, waiting=self.now.waiting[1:], doing="", share=-1.0)
            self._weighed.clear()       # there is more or less room now
        elif self._asked and not self.playing:
            number, going = key = self._asked.popleft()
            self._weighed[key] = self._clock()
            self._try(self._find_goes if going else self._find_cost, number, aloud=False)
        elif not self.playing and self._clock() >= self._next:
            aloud, self._aloud, self._next = self._aloud, False, self._clock() + EVERY
            self._say(looking=True)
            self._lacking = False
            seen = self._try(self._look, aloud=aloud)
            if seen:
                self._looked = self._clock()
            if seen and not self._lacking:
                self._wait = AGAIN
            else:
                self._next, self._wait = self._clock() + self._wait, min(AT_MOST, self._wait * 2)
            if not seen:
                self._try(self._count, aloud=False)     # that needs no internet
            self._say(looking=False, failed=not seen)

    def _try(self, act, *words, aloud=True):
        """Do something and tell how it went. Nothing that goes wrong here ends the thread."""
        try:
            act(*words)
            return True
        except Trouble as error:
            if aloud:
                self._say(note=str(error), good=False, lacking=error.lacking)
        except Exception:
            log.exception("the store has a problem")
            if aloud:
                self._say(note="That did not work.", good=False)
        return False

    def _count(self, **facts):
        """Look at what is installed, and what is newer in the store."""
        mine = shelf(self.home)
        offers = {offer.id: offer for offer in self.now.offers}
        updates = tuple(number for number, one in mine.items() if number in offers and is_newer(offers[number], one))
        self._say(mine=mine, updates=updates, **facts)

    def _look(self):
        tags = self._tags() if self.now.offers else {}
        try:
            text = load(self.address, LIST_MOST, tags)
            offers = read_list(text, self.address.rpartition("/")[0])
            self._say(offers=offers, checked=time.time())
            self._keep(text, tags)
            self._weighed.clear()
        except Same:
            offers = self.now.offers
            self._say(checked=time.time())
        self._count()
        for offer in offers:
            if self._orders or self._over:
                self._next = 0.0  # the pictures can wait
                return
            self._lacking = not self._cover(offer) or self._lacking
        wanted = {cover_file(offer).name for offer in offers}
        for file in CACHE.glob("*.jpg"):
            if file.name not in wanted:
                _clear(file)

    @staticmethod
    def _tags():
        """What the server has called the list that is here."""
        try:
            found = json.loads((CACHE / "catalog.tag").read_text(encoding="utf-8"))
            return {address: tag for address, tag in found.items() if isinstance(tag, str) and tag.isprintable()}
        except (OSError, ValueError, AttributeError):
            return {}

    @staticmethod
    def _keep(text, tags):
        """For the next start. The name comes last, so that it never belongs to an older list."""
        try:
            CACHE.mkdir(parents=True, exist_ok=True)
            (CACHE / "catalog.tag").unlink(missing_ok=True)
            disk.write(CACHE / "catalog.json", text)
            disk.write(CACHE / "catalog.tag", json.dumps(tags))
        except OSError as error:
            log.warning("the list cannot be kept: %s", error)

    def _find_cost(self, number):
        offer, mine = self.now.offer(number), self.now.mine.get(number)
        if offer is not None:
            old = Scales().weigh(mine.folder).bytes if mine is not None else 0
            self._say(costs={**self.now.costs, number: reckon(offer, old, needs(offer), mine.folder.parent if mine else self.place)})

    def _find_goes(self, number):
        wrong = []
        installed = apps.find(wrong=wrong)
        found = debian.unneeded(installed, without=number) if debian.has_helper() else []
        self._say(goes={**self.now.goes, number: debian.going(found, installed, without=number) if found and not wrong else ((), 0)})

    @staticmethod
    def _cover(offer):
        """Get the picture of an app. Returns False if it did not come."""
        file = cover_file(offer)
        if offer.cover and not file.exists():
            try:
                disk.write(file, load(offer.cover, COVER_MOST))
            except (Trouble, OSError) as error:
                log.info("no picture of %s: %s", offer.name, error)
                return False
        return True

    def _get(self, number):
        offer, mine = self.now.offer(number), self.now.mine.get(number)
        if offer is None:
            raise Trouble("The Pi Store does not have this app any more.")
        try:
            fetch(offer, mine.folder if mine else self.place / offer.id, lambda words, share: self._say(doing=words, share=share))
        except Trouble:
            self._count()
            raise
        done = f"{offer.name} is {'now version ' + offer.version if mine else 'installed'}."
        self._count(note=done, good=True, changes=self.now.changes + 1, restart=self.now.restart or number == SELF, lacking=0)

    def _remove(self, number, data, packages):
        mine = self.now.mine.get(number)
        if mine is None or number == SELF:
            raise Trouble("There is nothing to remove.")
        self._say(doing=f"Removing {mine.name}", share=-1.0)
        try:
            if mine.kind != "own" and examine(number, mine.name, mine.folder).kind == "own":
                raise Trouble(f"Somebody has changed {mine.name} here, and that would be lost. So nothing has been removed yet.")     # next time they are told before
            delete(mine, data=data)
            if packages and debian.has_helper() and debian.unneeded(apps.find()):
                self._say(doing=f"Removing what only {mine.name} needed")
                with alone():
                    debian.clean("packages")    # if this does not work, they are among the things that the settings can clean up
        finally:
            self._count(changes=self.now.changes + 1)
        self._say(note=f"{mine.name} is uninstalled.", good=True)


def cover_file(offer):
    return CACHE / f"{offer.id}-{offer.commit[:12]}.jpg"


# -- by hand ------------------------------------------------------------------------------------------
def main(arguments=None):
    parser = argparse.ArgumentParser(prog="pi_home.store", description="Get apps from the Pi Store without the home screen")
    parser.add_argument("--update", action="store_true", help="the newest version of everything that is installed")
    parser.add_argument("--get", nargs="+", default=[], metavar="APP", help="install these")
    options = parser.parse_args(arguments)
    logging.basicConfig(level=logging.ERROR, format="%(message)s")
    store, bad = Store(), 0
    store.begin()
    try:
        store._look()
    except Trouble as error:
        print(error, file=sys.stderr)
        return 1
    now, wanted = store.now, list(options.get)
    if options.update:
        wanted += now.updates
        for mine in now.mine.values():
            if mine.kind == "clone" and not now.comes_back(mine.id):  # from somewhere else
                try:
                    git(mine.folder, "pull", "--ff-only", "--quiet")
                    print(f"  {mine.name}")
                except Trouble as error:
                    print(f"  {mine.name}: {error}")
    for number in dict.fromkeys(wanted):
        offer, mine = now.offer(number), now.mine.get(number)
        if offer is None:
            print(f"  The Pi Store has no {number}.", file=sys.stderr)
            bad = 1
        elif mine is not None and not is_newer(offer, mine):
            print(f"  {offer.name} is here already")
        else:
            try:
                fetch(offer, mine.folder if mine else store.place / offer.id, packages=False)
                print(f"  {offer.name} {offer.version}")
            except Trouble as error:
                print(f"  {error}", file=sys.stderr)
                bad = 1
    return bad


if __name__ == "__main__":
    sys.exit(main())
