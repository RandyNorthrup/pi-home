"""The Pi Store: a list of apps in the internet, and getting, updating and removing them.

The list is one file, ``catalog.json`` of https://github.com/RandyNorthrup/pi-store.
For each app it names the place of its code and the exact commit that has been
tested. Git gets that commit and nothing else, and its name is also its checksum:
whatever arrives is what the list means.

A new version is put together in a folder of its own. Only when it is complete does
it change places with the old one, so a lost connection or a power cut never leaves
half an app behind. What an app remembers is in other places and stays.

All of this happens in one thread. Others read ``now`` and call ``look``, ``get``,
``remove`` and ``holds``. By hand, without the home screen:

    python3 -m pi_home.store --update           the newest version of everything
    python3 -m pi_home.store --get pi-motion-studio
"""

import argparse
from collections import deque
from dataclasses import dataclass, field, replace
import http.client
import json
import logging
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request

from . import apps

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
WAYS = "https"                                      # how Git may get something
LIST_MOST, COVER_MOST = 1_000_000, 3_000_000        # bytes
EVERY, FRESH = 6 * 3600.0, 600.0                    # seconds between two looks at the list, and after which it is not new any more
AGAIN, AT_MOST = 30.0, 3600.0                       # seconds after a look that failed. Doubles each time, up to the second
SLOW = 1800                                         # seconds that packages may take on an old Raspberry Pi
SPARE = 300_000_000                                 # bytes that stay free
OFFLINE = "The Pi Store cannot be reached. Is this Raspberry Pi in the internet?"
BUSY = "The Pi Store has a problem right now. Please try it again later."
FULL = "There is not enough space on the SD card for {}."
INSTALLER = "sudo pi-home/scripts/install.sh"


class Trouble(Exception):
    """The text is for the person in front of the display."""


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


@dataclass(frozen=True)
class Now:
    offers: tuple = ()
    mine: dict = field(default_factory=dict)        # id: Mine, with Pi Home itself
    updates: tuple = ()     # ids
    checked: float = 0.0    # time.time() of the last look that worked
    looking: bool = False
    waiting: tuple = ()     # ids of what is to be done, the first one right now
    doing: str = ""         # in words
    share: float = -1.0     # how much of it is done. Below zero: nobody knows
    note: str = ""          # how the last thing went, until the display has told it
    last: str = ""          # the same, for pages on phones. It stays
    good: bool = True
    changes: int = 0        # grows whenever an app has come, gone or changed
    restart: bool = False   # Pi Home has a new version of itself

    def offer(self, number):
        return next((offer for offer in self.offers if offer.id == number), None)


# -- the list ------------------------------------------------------------------------------
def load(address, most):
    """Read a file from the internet."""
    if not address.startswith("https://"):
        raise Trouble("The address of the Pi Store has to start with https://")
    # From here on it is https.
    request = urllib.request.Request(address, headers={"User-Agent": "Pi-Home"})  # noqa: S310
    try:
        with urllib.request.urlopen(request, timeout=15) as answer:  # noqa: S310  # nosec B310
            data = answer.read(most + 1)
    except (OSError, http.client.HTTPException, ValueError) as error:
        log.info("%s: %s", address, error)
        raise Trouble(BUSY if isinstance(error, urllib.error.HTTPError) else OFFLINE) from error
    if len(data) > most:
        raise Trouble("The Pi Store sends something that is too large.")
    return data


def _text(data, name, most):
    value = data.get(name, "")
    return " ".join(value.split())[:most] if isinstance(value, str) else ""


def read_offer(data, base=""):
    """One app of the list, or ValueError."""
    if not isinstance(data, dict):
        raise ValueError("not an object")
    for name, form in ("id", ID), ("code", CODE), ("commit", COMMIT), ("version", VERSION):
        if not isinstance(data.get(name), str) or not form.fullmatch(data[name]):
            raise ValueError(f"no proper {name}")
    if not _text(data, "name", 40) or type(data.get("date")) is not int or type(data.get("size", 0)) is not int:
        raise ValueError("no proper name, date or size")
    cover = data.get("cover", "")
    cover = f"{base}/{cover}" if isinstance(cover, str) and re.fullmatch(r"covers/[\w-]+\.jpg", cover) else ""
    return Offer(data["id"], _text(data, "name", 40), data["code"], data["version"], data["commit"], data["date"], max(0, data.get("size", 0)),
                 _text(data, "about", 80), _text(data, "more", 600), _text(data, "needs", 160), cover)


def read_list(text, base=""):
    """All apps of a list, in its order. What makes no sense is left out."""
    try:
        data = json.loads(text)
        entries = data["apps"]
        if data["format"] != FORMAT:
            raise Trouble("The Pi Store needs a newer Pi Home. Its installer can update it.")
        if not isinstance(entries, list):
            raise TypeError
    except (ValueError, KeyError, TypeError) as error:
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
    "GIT_TERMINAL_PROMPT": "0", "LC_ALL": "C", "GIT_CONFIG_COUNT": "4",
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
            raise Trouble(FULL.format("this"))
        lost = any(words in text for words in ("unable to access", "Could not resolve", "early EOF", "RPC failed"))
        if lost and "returned error: " not in text:  # else GitHub is there, and has a problem itself
            raise Trouble("The connection to the internet was lost. Please try it again.")
        raise Trouble("It could not be downloaded. Please try it again later.")
    return answer.decode(errors="replace").strip()


def examine(number, name, folder, data=()):
    """What is known about a folder with an app."""
    own = Mine(number, name, folder, data=data)
    if not (folder / ".git").is_dir():
        return own
    try:
        commit, date = git(folder, "log", "-1", "--format=%H %ct").split()
        if git(folder, "status", "--porcelain") or git(folder, "rev-list", "--count", "--branches", "--not", "--remotes") != "0":
            return own  # somebody works on it here
    except (Trouble, ValueError):
        return own
    found = replace(own, kind="clone", commit=commit, date=int(date))
    try:
        mark = json.loads((folder / ".git" / MARK).read_text(encoding="utf-8"))
        if mark["commit"] == commit:
            return replace(found, kind="store", version=str(mark["version"]))
    except (OSError, ValueError, KeyError, TypeError):
        pass
    return found


def is_newer(offer, mine):
    """Whether the store has something better than what is here. A copy of somebody's own is never touched."""
    if mine.kind == "own" or offer.commit == mine.commit:
        return False
    return mine.kind == "store" or offer.date > mine.date


# -- getting and removing ----------------------------------------------------------------------
def _clear(folder):
    """Delete a folder of the store. Git keeps some files read-only, and Windows then refuses to delete them."""
    def force(act, path, _error):
        os.chmod(path, 0o700)
        act(path)

    if folder.exists():
        shutil.rmtree(folder, **({"onexc": force} if sys.version_info >= (3, 12) else {"onerror": force}))


def _swap(fresh, target):
    """Put a complete folder into its place, and bring the old one back if that does not work."""
    old = target.parent / WORK / "old" / target.name
    _clear(old)
    old.parent.mkdir(parents=True, exist_ok=True)
    if hasattr(os, "sync"):
        os.sync()  # after a power cut the new files are really there
    if target.exists():
        target.rename(old)
    try:
        fresh.rename(target)
    except OSError:
        if old.exists():
            old.rename(target)
        raise
    if hasattr(os, "sync"):
        os.sync()
    _clear(old)


def tidy(place):
    """Empty the folder of the store. If a swap was not finished, for example because of a power cut, the old version comes back."""
    work = place / WORK
    if not work.is_dir():
        return
    try:
        for old in (work / "old").glob("*"):
            if not (place / old.name).exists():
                old.rename(place / old.name)
        _clear(work)
    except OSError as error:
        log.warning("%s could not be cleaned up: %s", work, error)


def missing(packages):
    """Those packages of Raspberry Pi OS that are not installed. None on other systems."""
    if not packages or shutil.which("dpkg-query") is None:
        return []
    answer = subprocess.run(["dpkg-query", "-W", "-f", "${Package} ${db:Status-Status}\n", *packages], capture_output=True, text=True, check=False)  # noqa: S607
    there = {line.split()[0] for line in answer.stdout.splitlines() if line.endswith(" installed")}
    return [name for name in packages if name not in there]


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
    fresh = target.parent / WORK / "new" / target.name
    try:
        _clear(fresh)
        fresh.mkdir(parents=True)
        if shutil.disk_usage(fresh).free < 3 * offer.size + SPARE:
            raise Trouble(FULL.format(offer.name))
        words = f"Downloading {offer.name}"
        tell(words, 0.0)
        git(fresh, "init", "--quiet", "--initial-branch=main")
        git(fresh, "remote", "add", "origin", offer.code)
        git(fresh, "fetch", "--depth", "1", "--no-tags", "--progress", "origin", offer.commit, tell=lambda share: tell(words, share * 0.9))
        git(fresh, "checkout", "--detach", "--progress", "FETCH_HEAD", tell=lambda share: tell(words, 0.9 + share * 0.1))
        if git(fresh, "rev-parse", "HEAD") != offer.commit:
            raise Trouble(f"{offer.name} is not what the Pi Store has promised.")
        if offer.id == SELF:
            if not (fresh / "pi_home" / "__main__.py").is_file():
                raise Trouble("This version of Pi Home is not complete.")
        else:
            try:
                app = apps.read(fresh / apps.MANIFEST)
            except (OSError, ValueError) as error:
                raise Trouble(f"{offer.name} has a mistake in this version. Please try it again later.") from error
            if packages:
                tell(f"Getting what {offer.name} needs", -1.0)
                get_packages(app.packages, offer.name)
        (fresh / ".git" / MARK).write_text(json.dumps({"version": offer.version, "commit": offer.commit}), encoding="utf-8")
        tell(f"Installing {offer.name}", -1.0)
        _swap(fresh, target)
    except PermissionError as error:
        raise Trouble(f"Pi Home may not write to {target.parent}.") from error
    except OSError as error:
        log.exception("%s could not be installed", offer.name)
        raise Trouble(FULL.format(offer.name) if error.errno == 28 else f"{offer.name} could not be installed.") from error
    finally:
        tidy(target.parent)


def kept(data):
    """The files and folders in which an app remembers something, as far as they exist."""
    return [path for path in (Path.home() / name for name in data) if path.exists()]


def size_of(paths):
    """In bytes."""
    return sum(file.lstat().st_size for path in paths for file in ([path, *path.rglob("*")] if path.is_dir() else [path]))


def delete(mine, *, data=False):
    """Uninstall an app, and if somebody wants that, everything that it remembers."""
    gone = mine.folder.parent / WORK / "gone" / mine.folder.name
    try:
        _clear(gone)
        gone.parent.mkdir(parents=True, exist_ok=True)
        mine.folder.rename(gone)    # at once, and not bit by bit
        for path in kept(mine.data) if data else ():
            _clear(path) if path.is_dir() and not path.is_symlink() else path.unlink()
        tidy(mine.folder.parent)
    except OSError as error:
        log.warning("%s could not be removed: %s", mine.folder, error)
        raise Trouble(f"{mine.name} could not be removed completely.") from error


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
        self.now, self.resting = Now(), False       # resting: an app is on. It gets the whole Raspberry Pi
        self._clock, self._orders, self._wake, self._over = clock, deque(), threading.Event(), False
        self._lock, self._next, self._looked = threading.Lock(), 0.0, -1e9
        self._wait, self._aloud = AGAIN, False      # aloud: somebody waits for the answer
        self._lacking = False                       # a picture did not come, so look again soon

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

    def remove(self, number, *, data=False):
        self._order(number, self._remove, number, data)

    def holds(self, number):
        """Whether something is to be done with an app, so that it cannot start right now."""
        return number in self.now.waiting

    def _order(self, number, act, *words):
        with self._lock:
            if number not in self.now.waiting:
                self._orders.append((act, words))
                self.now = replace(self.now, waiting=(*self.now.waiting, number), note="")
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
            self._wake.wait(5.0 if not self._orders else 0.0)
            self._wake.clear()

    def begin(self):
        """What is known without the internet."""
        for place in {self.place, self.home.parent}:
            tidy(place)
        try:
            text = (CACHE / "catalog.json").read_bytes()
            self._say(offers=read_list(text, self.address.rpartition("/")[0]))
        except (OSError, Trouble):
            pass
        self._count()

    def step(self):
        if self._orders:
            act, words = self._orders.popleft()
            self._try(act, *words)
            with self._lock:
                self.now = replace(self.now, waiting=self.now.waiting[1:], doing="", share=-1.0)
        elif not self.resting and self._clock() >= self._next:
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
            self._say(looking=False)

    def _try(self, act, *words, aloud=True):
        """Do something and tell how it went. Nothing that goes wrong here ends the thread."""
        try:
            act(*words)
            return True
        except Trouble as error:
            if aloud:
                self._say(note=str(error), good=False)
        except Exception:
            log.exception("the store has a problem")
            self._say(note="That did not work.", good=False)
        return False

    def _count(self, **facts):
        """Look at what is installed, and what is newer in the store."""
        mine = shelf(self.home)
        offers = {offer.id: offer for offer in self.now.offers}
        updates = tuple(number for number, one in mine.items() if number in offers and is_newer(offers[number], one))
        self._say(mine=mine, updates=updates, **facts)

    def _look(self):
        text = load(self.address, LIST_MOST)
        offers = read_list(text, self.address.rpartition("/")[0])
        CACHE.mkdir(parents=True, exist_ok=True)
        fresh = CACHE / "catalog.new"
        fresh.write_bytes(text)
        fresh.replace(CACHE / "catalog.json")
        self._say(offers=offers, checked=time.time())
        self._count()
        for offer in offers:
            if self._orders or self._over:
                self._next = 0.0  # the pictures can wait
                return
            self._lacking = not self._cover(offer) or self._lacking
        wanted = {cover_file(offer).name for offer in offers}
        for file in CACHE.glob("*.jpg"):
            if file.name not in wanted:
                file.unlink(missing_ok=True)

    @staticmethod
    def _cover(offer):
        """Get the picture of an app. Returns False if it did not come."""
        file = cover_file(offer)
        if offer.cover and not file.exists():
            try:
                fresh = file.with_suffix(".new")
                fresh.write_bytes(load(offer.cover, COVER_MOST))
                fresh.replace(file)
            except (Trouble, OSError) as error:
                log.info("no picture of %s: %s", offer.name, error)
                return False
        return True

    def _get(self, number):
        offer, mine = self.now.offer(number), self.now.mine.get(number)
        if offer is None:
            raise Trouble("The Pi Store does not have this app any more.")
        if mine is not None and mine.kind == "own":
            raise Trouble(f"{mine.name} has not come from the Pi Store, so it stays as it is. Uninstall it first to get the one of the store.")
        fetch(offer, mine.folder if mine else self.place / offer.id, lambda words, share: self._say(doing=words, share=share))
        done = f"{offer.name} is {'now version ' + offer.version if mine else 'installed'}."
        self._count(note=done, good=True, changes=self.now.changes + 1, restart=self.now.restart or number == SELF)

    def _remove(self, number, data):
        mine = self.now.mine.get(number)
        if mine is None or number == SELF:
            raise Trouble("There is nothing to remove.")
        self._say(doing=f"Removing {mine.name}", share=-1.0)
        try:
            delete(mine, data=data)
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
            if mine.kind == "clone" and now.offer(mine.id) is None:  # from somewhere else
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
