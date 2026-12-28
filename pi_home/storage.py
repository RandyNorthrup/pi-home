"""What takes the room on the card, and keeping the card tidy.

One thread with a low rank does all of it: it adds up what there is (see scales.py), and
deletes what somebody has chosen, or what nobody misses (see clean.py). Others read ``now``
and call ``look``, ``open``, ``clean``, ``clear`` and ``erase``. So no frame of the home
screen ever waits for the card.

It also looks after the card by itself, but never while an app is on:

- A minute after the start, and then once a day, leftovers of interrupted downloads and
  packages that are installed already go.
- When room gets short, everything goes that nobody misses, and caches only if the rest was
  not enough. What an app needs hours to make again (see apps.py) is the very last thing, and
  never a part of cleaning up. The home screen then says so in one line. Room is short below 5 percent of the
  card, because a card without free blocks gets slow and wears out, but not below 2 GB: a new
  version of a large app with its packages needs that much. And 5 GB are enough for any card.
"""

import base64
from collections import deque
from dataclasses import dataclass, field, replace
import hashlib
import heapq
import logging
import os
from pathlib import Path
import shutil
import threading
import time

from . import apps as shelf, clean as broom, packages, store as stores
from .files import HIDDEN, Refused, is_folder, words as amount
from .pace import easy, step_back
from .scales import Scales, Stopped, weight

log = logging.getLogger(__name__)

SHARE, LEAST, MOST = 0.05, 2_000_000_000, 5_000_000_000     # of the card that should be free, and in bytes at least and at most
FIRST, DAILY, CHECK = 60.0, 86_400.0, 30.0      # seconds until it looks after the card, between two times, and between two looks at how much is free
AGAIN = 6 * 3600.0                              # seconds until it tries once more to make room by itself
FRESH = 30.0                                    # seconds after which the list is counted again while somebody looks at it
KEEP = 600.0                                    # seconds between two times that something is written about this to the card
SHOW = 0.4                                      # seconds between two steps that people see while it counts
ITEMS, LISTS = 200, 4                           # things in a folder that people get to see, the largest ones, and folders that are remembered
WORTH = 1_000_000                               # bytes. Less than that is not worth a word
GENTLE = "leftovers", "downloads", "logs", "packages"       # what goes first when room is short


@dataclass(frozen=True)
class Hoard:
    """What an app needs hours to make again."""
    path: str
    title: str
    loss: str
    size: int = 0


@dataclass(frozen=True)
class Thing:
    """A line in the list."""
    kind: str               # "app", "home" for Pi Home itself, "folder", or "rest" for files that are in no folder of an app
    id: str                 # of the app, or the path of the folder
    name: str
    size: int = 0           # bytes. For an app without its cache
    files: int = 0
    code: int = 0           # of an app: its own folder
    data: int = 0           # what it remembers
    cache: int = 0          # what comes back by itself
    costly: tuple = ()      # Hoards. ``size`` has them in it, and ``data`` has not

    @property
    def key(self):
        return f"{self.kind}:{self.id}"


@dataclass(frozen=True)
class Item:
    """Something in a folder of people."""
    name: str               # it may begin with folders
    size: int
    files: int              # in a folder
    folder: bool
    mark: str               # stands for exactly this, with this content. So nobody deletes something else than what they have seen

    @property
    def label(self):
        """The name for people."""
        half = HIDDEN.fullmatch(self.name.rpartition("/")[2])
        return f"{half[3]} (not complete)" if half else self.name


@dataclass(frozen=True)
class Listing:
    path: str
    items: tuple = ()       # the largest ones first
    size: int = 0           # of everything in the folder
    count: int = 0          # how many there are
    looking: bool = False
    gone: bool = False


@dataclass(frozen=True)
class Now:
    total: int = 0          # bytes of the card
    free: int = 0
    things: tuple = ()      # the largest one first
    waste: tuple = ()       # what can be cleaned up: clean.Waste
    known: bool = False     # whether everything has been counted at least once
    looking: bool = False
    busy: str = ""          # what happens right now, in words
    note: str = ""          # how the last thing went
    good: bool = True
    line: str = ""          # for the home screen
    short: bool = False     # whether there is not enough room
    helper: bool = False    # whether the installer has set up what removes packages and logs
    other: tuple = ()       # (bytes, free ones) of the disk with the files, if that is not the card
    listings: dict = field(default_factory=dict)

    def thing(self, kind, number):
        return next((thing for thing in self.things if thing.kind == kind and thing.id == number), None)

    @property
    def can_go(self):
        """What can be cleaned up right now."""
        return tuple(waste for waste in self.waste if self.helper or not waste.root)

    @property
    def spare(self):
        return sum(waste.size for waste in self.can_go)

    @property
    def parts(self):
        """The bytes of (apps, files, the system, what can be cleaned up, what is free). Together they are the card."""
        ours = sum(thing.size for thing in self.things if thing.kind in ("app", "home"))
        files = 0 if self.other else sum(thing.size for thing in self.things if thing.kind in ("folder", "rest"))
        return ours, files, max(0, self.total - self.free - ours - files - self.spare), self.spare, self.free


def limit(total):
    """Bytes that should be free on a card of this size."""
    return max(LEAST, min(MOST, int(total * SHARE)))


def _mark(path, *facts):
    """Eight letters and digits, so that a phone can send many of them at once."""
    return base64.urlsafe_b64encode(hashlib.blake2b("\0".join(map(str, (path, *facts))).encode("utf-8", "surrogatepass"), digest_size=6).digest()).decode()


def many(count, word="file"):
    return f"{count:,} {word}{'' if count == 1 else 's'}"


class Storage(threading.Thread):
    def __init__(self, store, files, *, clock=time.monotonic):
        super().__init__(daemon=True, name="storage")
        self.store, self.files, self.now, self.playing = store, files, Now(), ""        # playing: the app that is on
        self._clock, self._rest = clock, easy()
        self._scales = Scales(self._breath, odd=lambda name: name.startswith(".pi-home-"))
        self._lock, self._wake, self._over = threading.Lock(), threading.Event(), False
        self._orders, self._wanted, self._counting = deque(), False, False
        self._looked, self._shown, self._saved, self._rescued = -1e9, -1e9, -1e9, -1e9      # when that was
        self._due, self._check = clock() + FIRST, -1e9
        self._apart = None, ((), 0)     # packages that no app needs, and for which apps and packages that is right

    # -- for other threads ------------------------------------------------------------------
    def look(self):
        """Somebody looks at the list."""
        if not self._wanted and not self.now.looking and self._clock() - self._looked > FRESH:
            self._wanted = True
            self._wake.set()

    def seen(self):
        """Somebody has read the line on the home screen. It only stays if there is still something to do."""
        if self.now.line and not self.now.short:
            self._say(line="")

    def forget_note(self):
        self._say(note="", good=True)

    def open(self, path):
        """Somebody looks into a folder of people. ``listings`` then gets what is in it."""
        if path not in self.now.listings:
            self._put(Listing(path, looking=True))
        self._order(self._open, path)

    def clean(self):
        self._order(self._clean, busy="Cleaning up")

    def clear(self, number):
        """Empty the caches of an app."""
        self._order(self._clear, number, busy="Clearing the cache")

    def drop(self, number, path):
        """Delete what this app needs hours to make again. ``path``: of the Hoard."""
        self._order(self._drop, number, path, busy="Deleting")

    def erase(self, path, marks):
        """Delete these things in a folder of people. ``marks``: of the Items."""
        marks = frozenset(marks)
        self._order(self._erase, path, marks, busy=f"Deleting {many(len(marks), 'thing')}" if len(marks) > 1 else "Deleting")

    def play(self, number):
        """An app has the display from now on. Only what somebody has asked for goes on."""
        self.playing = number
        self._say(listings={})

    def rest(self):
        self.playing = ""
        self._wake.set()

    def close(self):
        self._over = True
        self._wake.set()

    def _order(self, act, *words, busy=""):
        with self._lock:
            if (act, words, busy) not in self._orders:
                self._orders.append((act, words, busy))
            if busy:
                self.now = replace(self.now, busy=busy, note="", good=True)
        self._wake.set()

    def _say(self, **facts):
        with self._lock:
            self.now = replace(self.now, **facts)

    # -- the thread ----------------------------------------------------------------------------
    def run(self):
        step_back()
        self.begin()
        while not self._over:
            self.step()
            self._wake.wait(0.0 if self._orders or self._wanted and not self.playing else 5.0)
            self._wake.clear()

    def begin(self):
        """What was known the last time, without looking at anything but the names of the apps."""
        try:
            self._scales.load(self._file())
            self._measure()
            self._weigh_all(ask=False)
        except Stopped:
            pass
        except Exception:
            log.exception("what was known about the storage is of no use")

    @staticmethod
    def _file():
        return stores.CACHE.parent / "sizes"

    def step(self):
        try:
            if self._clock() - self._check >= CHECK:
                self._measure()
            if self._orders:
                self._obey()
            elif self.playing:
                return
            elif self._wanted:
                self._wanted = False
                self._count()
            elif self.store.now.waiting:
                return      # it needs the card and the lock of apt
            elif self._clock() >= self._due:
                self._due = self._clock() + DAILY
                self._count()
                self._tidy(("leftovers", "downloads"))
            elif self.now.short and self._clock() - self._rescued > AGAIN:
                self._make_room()
        except Stopped:
            pass
        except Exception:
            log.exception("the storage has a problem")

    def _obey(self):
        act, words, busy = self._orders.popleft()
        try:
            if busy:
                self._say(busy=busy)
            act(*words)
        except Refused as error:
            self._say(note=str(error), good=False)
        except Stopped:
            raise
        except Exception:
            log.exception("that did not work")
            self._say(note="That did not work.", good=False)
        finally:
            if busy:
                self._say(busy="")
                self._looked, self._wanted = -1e9, True      # what is on the card has changed

    def _breath(self):
        """Called for each file: others come first."""
        self._rest()
        if self._over or self._counting and (self.playing or self._orders):
            raise Stopped

    def _measure(self):
        self._check = self._clock()
        card = shutil.disk_usage(Path.home())
        total, free = card.used + card.free, card.free      # what Linux keeps for itself is no room for anybody
        now, short, helper, other = self.now, free < limit(total), packages.has_helper(), ()
        try:
            if os.stat(self.files.place).st_dev != os.stat(Path.home()).st_dev:
                disk = shutil.disk_usage(self.files.place)
                other = disk.used + disk.free, disk.free
        except OSError:
            pass
        if (total, short, helper, other) != (now.total, now.short, now.helper, now.other) or abs(free - now.free) > WORTH / 2:
            line = f"Only {amount(free)} free" if short else "" if now.short else now.line
            self._say(total=total, free=free, short=short, helper=helper, other=other, line=line)

    # -- counting ---------------------------------------------------------------------------------
    def _count(self):
        self._say(looking=True)
        self._counting = True
        try:
            self._scales.begin()
            self._weigh_all()
            self._scales.end()
            self._looked = self._clock()
        except Stopped:
            self._wanted = not self.playing     # what is known by now stays, so the next time is short
            raise
        finally:
            self._counting = False
            self._say(looking=False)
        if self._scales.changed and self._clock() - self._saved > KEEP:
            self._saved = self._clock()
            self._scales.save(self._file())

    def _weigh_all(self, *, ask=True):
        everything = shelf.find()
        old, found = {} if self.now.known else {thing.key: thing for thing in self.now.things}, []
        for thing in self._things(everything, ask):
            found.append(thing)
            old.pop(thing.key, None)
            if ask and not self.now.known and self._clock() - self._shown > SHOW:       # the first time, people see how it goes on
                self._shown = self._clock()
                self._say(things=self._sorted([*found, *old.values()]))
        self._say(things=self._sorted(found))
        self._say(waste=self._waste(everything, ask), **({"known": True} if ask else {}))

    @staticmethod
    def _sorted(things):
        return tuple(sorted(things, key=lambda thing: (-thing.size - thing.cache, thing.name.casefold(), thing.key)))       # a card gives room in pieces, so many are of the same size

    def _things(self, everything, ask):
        """Everything in the list, one after the other. Without ``ask``, only what is remembered."""
        def weigh(path, without=()):
            return self._scales.weigh(path, without=without, ask=ask)

        home = Path.home().resolve()
        for app in everything:
            caches, costly = broom.caches(app, everything, self.files.place), broom.costly(app, everything, self.files.place)
            data = [path for path in (broom.reach(home, name) for name in app.data) if path is not None]
            data = [path for path in data if not any(other in path.parents for other in data)]
            weights = [weigh(app.folder)], [weigh(path, [*caches, *(path for _, path in costly)]) for path in data], [weigh(path) for path in caches], [weigh(path) for _, path in costly]
            if None not in (one for part in weights for one in part):
                code, kept, cache, hoards = (sum(one.bytes for one in part) for part in weights)
                yield Thing("app", app.id, app.name, code + kept + hoards, code=code, data=kept, cache=cache,
                            costly=tuple(Hoard(one.path, one.title, one.loss, found.bytes) for (one, _), found in zip(costly, weights[3], strict=True)))
        code = weigh(self.store.home)
        if code is not None:
            yield Thing("home", stores.SELF, "Pi Home", code.bytes, code=code.bytes)
        folders = {path: folder for path, folder in self.files.folders.items() if broom.reach(self.files.place, path)}
        places = {path: self.files.place / path for path in folders}
        for path, folder in folders.items():
            found = weigh(places[path], [other for other in places.values() if other != places[path]])
            if found is not None:
                yield Thing("folder", path, folder.title, found.bytes, found.files)
        rest = weigh(os.path.realpath(self.files.place), [os.path.realpath(place) for place in places.values()])
        if rest is not None and rest.files:
            yield Thing("rest", "", "Other files", rest.bytes, rest.files)

    # -- what can go ---------------------------------------------------------------------------------
    def _waste(self, everything, ask=True):
        """What nobody would miss: (Waste, ...)."""
        found = [broom.Waste("downloads", broom.downloads(), root=True), broom.Waste("logs", broom.old_logs(), root=True)]
        if ask:
            names, size = self._unneeded(everything)
            found.append(broom.Waste("packages", size, names, root=True))
        found.append(broom.Waste("leftovers", sum(size for _, size in self._leftovers())))
        weights = [(app.name, sum(self._scales.weigh(path).bytes for path in broom.caches(app, everything, self.files.place))) for app in everything if app.id != self.playing] if ask else []
        weights.append(("the system", sum(self._scales.weigh(path).bytes for path in broom.shared()) if ask else 0))
        found.append(broom.Waste("caches", sum(size for _, size in weights), tuple(name for name, size in weights if size >= WORTH)))
        return tuple(sorted((waste for waste in found if waste.size > 0), key=lambda waste: -waste.size))

    def _unneeded(self, everything):
        """(packages, bytes) that no app needs any more. apt takes seconds for that, so it is only asked if something has changed."""
        wrong, times = [], []
        shelf.find(wrong=wrong)
        if wrong:       # it may need some of them
            return (), 0
        for file in packages.LIST, Path("/var/lib/dpkg/status"):
            try:
                times.append(file.stat().st_mtime_ns)
            except OSError:
                times.append(0)
        key = tuple(times), frozenset((app.id, app.packages) for app in everything)
        if self._apart[0] != key:
            self._apart = key, packages.going(packages.unneeded(everything), everything)
        return self._apart[1]

    def _leftovers(self):
        """[(path, bytes)] of what interrupted downloads have left: in the store, and of files that wait for their rest for more than three days."""
        found, hour = [], time.time() - 3600
        if not self.store.now.waiting:
            found += [(work, self._scales.weigh(work).bytes) for work in (place / stores.WORK for place in self.store.rooms) if is_folder(work)]
        for path in (*stores.CACHE.glob("*.new"), *map(Path, self._scales.odd_ones())):
            try:
                facts = os.lstat(path)
            except OSError:
                continue
            late = hour if path.parent == stores.CACHE else self.files.expired()
            if facts.st_mtime < late and (path.parent == stores.CACHE or HIDDEN.fullmatch(path.name)):
                found.append((path, weight(facts)))
        return found

    # -- deleting ------------------------------------------------------------------------------------
    def _clean(self):
        """Everything that nobody misses, because somebody wants that."""
        if self.store.now.waiting:
            raise Refused("The Pi Store is just installing something. Please clean up when that is done.")
        freed, bad = self._sweep(broom.WORDS)
        self._measure()
        if bad:
            self._say(note=f"{amount(freed)} have been freed. This could not be cleaned up: {', '.join(broom.WORDS[kind].split(',')[0].lower() for kind in bad)}.", good=False)
        else:
            self._say(note=f"{amount(freed)} have been freed. {amount(self.now.free)} are free now." if freed >= WORTH else "Everything was tidy already.")

    def _tidy(self, kinds):
        """The same without a word, and only if it is worth it."""
        if sum(waste.size for waste in self.now.can_go if waste.kind in kinds) >= WORTH:
            freed, _ = self._sweep(kinds)
            log.info("%s have been cleaned up", amount(freed))
            self._looked = -1e9

    def _make_room(self):
        """There is not enough room."""
        self._rescued = self._clock()
        self._count()
        freed, _ = self._sweep(GENTLE)
        self._measure()
        if self.now.short and not self.playing:
            freed += self._sweep(("caches",))[0]
            self._measure()
        gone = []
        if self.now.short and not self.playing:
            gone, more = self._sweep_costly()
            freed += more
            self._measure()
        log.warning("room was short. %s have been freed, %s are free now", amount(freed), amount(self.now.free))
        if not self.now.short and freed >= WORTH:
            self._say(line=f"{amount(freed)} cleaned up" + (f", with {' and '.join(gone)}" if gone else ""))
        self._looked = -1e9

    def _sweep(self, kinds):
        """Remove all waste of these kinds. Returns (bytes, the kinds with which that did not work)."""
        everything, helper = shelf.find(), packages.has_helper()
        before = {waste.kind: waste.size for waste in self._waste(everything) if waste.kind in kinds and (helper or not waste.root)}
        if {"downloads", "logs"} & set(before):
            packages.clean("clean")
        if "packages" in before:
            with stores.alone(wait=False) as first:
                if first:
                    packages.clean("packages")
        if "leftovers" in before:
            self._sweep_leftovers()
        if "caches" in before:
            self._sweep_caches(everything)
        after = {waste.kind: waste.size for waste in self._waste(everything)}
        left = {kind: after.get(kind, 0) for kind in before}
        return sum(max(0, before[kind] - left[kind]) for kind in before), tuple(kind for kind in before if left[kind] > max(WORTH, before[kind] / 2))

    def _sweep_leftovers(self):
        for path, _ in self._leftovers():
            if path.parent == stores.CACHE:
                path.unlink(missing_ok=True)
            elif path.name != stores.WORK:
                self.files.expire(path)
        self.store.sweep()

    def _sweep_caches(self, everything):
        for app in everything:
            if not self.store.holds(app.id):
                self._empty(app, broom.caches(app, everything, self.files.place))
        for path in broom.shared():
            broom.empty(path, stores._clear)

    def _sweep_costly(self):
        """The last thing before room for people themselves has to come from their files. Returns ([what it was], bytes)."""
        gone, freed, everything = [], 0, shelf.find()
        for app in everything:
            for one, path in broom.costly(app, everything, self.files.place):
                size = self._scales.weigh(path).bytes
                if size >= WORTH and not self.store.holds(app.id) and self._empty(app, (path,)):
                    log.warning("%s: %s had to go, because the card is full", app.name, one.path)
                    gone.append(f"{one.title} of {app.name}")
                    freed += size
        return gone, freed

    def _empty(self, app, paths):
        """Empty these, unless the app is on. Returns whether all of it is gone."""
        return all([broom.empty(path, stores._clear, lambda: self._over or self.playing == app.id) for path in paths if self.playing != app.id])

    def _at_rest(self, number):
        """(this app, all apps), if nobody needs it at the moment."""
        everything = shelf.find()
        app = next((app for app in everything if app.id == number), None)
        if app is None:
            raise Refused("This app is not here any more.")
        if number == self.playing or self.store.holds(number):
            raise Refused(f"{app.name} is on, or is just being changed. Please try it again later.")
        return app, everything

    def _drop(self, number, path):
        app, everything = self._at_rest(number)
        one, place = next(((one, place) for one, place in broom.costly(app, everything, self.files.place) if one.path == path), (None, None))
        if one is None:
            raise Refused("This is not here any more.")
        before = self._scales.weigh(place).bytes
        good = self._empty(app, (place,))
        self._measure()
        self._say(note=f"Deleted: {one.title}. {amount(before - self._scales.weigh(place).bytes)} have been freed." if good else f"Not all of this could be deleted: {one.title}.", good=good)

    def _clear(self, number):
        app, everything = self._at_rest(number)
        before = self._weight_of_caches(app, everything)
        good = self._empty(app, broom.caches(app, everything, self.files.place))
        freed = before - self._weight_of_caches(app, everything)
        self._say(note=f"{amount(freed)} have been freed." if good else f"Not all of the cache of {app.name} could be cleared.", good=good)

    def _weight_of_caches(self, app, everything):
        return sum(self._scales.weigh(path).bytes for path in broom.caches(app, everything, self.files.place))

    # -- folders of people -----------------------------------------------------------------------------
    def _items(self, path):
        """Everything in a folder, one after the other. A folder of an app has a line of its own in the list, so it is left out here."""
        _, place = self.files.find(path, anywhere=True)
        waiting = [("", place)]
        while waiting:
            before, folder = waiting.pop()
            with os.scandir(folder) as entries:
                for entry in entries:
                    self._breath()
                    name = before + entry.name
                    full = f"{path}/{name}" if path else name
                    if entry.name.startswith(".") and not HIDDEN.fullmatch(entry.name) or full in self.files.folders:
                        continue
                    deep = entry.is_dir(follow_symlinks=False)
                    if deep and any(known.startswith(f"{full}/") for known in self.files.folders):
                        waiting.append((f"{name}/", entry.path))
                    elif item := self._item(name, full, entry.path, deep):
                        yield item

    def _item(self, name, full, path, folder, *, fresh=False):
        """One thing in a folder of people, or None if it has gone. ``fresh``: look at every file in it, whatever is remembered."""
        if folder:
            found = self._scales.weigh(path, fresh=fresh)
            return Item(name, found.bytes, found.files, True, _mark(full, found.files, found.stamp))
        try:
            facts = os.lstat(path)
        except OSError:
            return None
        return Item(name, weight(facts), 1, False, _mark(full, facts.st_size, facts.st_mtime_ns, facts.st_ctime_ns))

    def _open(self, path):
        size = count = 0

        def counted():
            nonlocal size, count
            for item in self._items(path):
                size, count = size + item.size, count + 1
                yield item
        try:
            largest = heapq.nsmallest(ITEMS, counted(), key=lambda item: (-item.size, item.name.casefold(), item.name))
        except (OSError, Refused):
            self._put(Listing(path, gone=True))
            return
        self._put(Listing(path, tuple(largest), size, count))

    def _put(self, listing):
        with self._lock:
            kept = [(path, one) for path, one in self.now.listings.items() if path != listing.path][-LISTS + 1:]
            self.now = replace(self.now, listings={**dict(kept), listing.path: listing})

    def _erase(self, path, marks):
        try:
            _, place = self.files.find(path, anywhere=True)
            chosen = [item for item in self._items(path) if item.mark in marks]
        except OSError as error:
            raise Refused("This folder is not there any more.") from error
        done, freed = [], 0
        try:
            for item in chosen:
                full = f"{path}/{item.name}" if path else item.name
                now = self._item(item.name, full, place / item.name, item.folder, fresh=True)       # the others before it may have taken a while
                if now is None or now.mark != item.mark:
                    continue
                folder, _, name = full.rpartition("/")
                self.files.delete(folder, name, anywhere=True)
                done.append(item)
                freed += item.size
        finally:
            self._open(path)
            self._measure()
        if len(done) < len(marks):
            raise Refused("Something in this folder has changed meanwhile, so not everything was deleted. Please look again.")
        what = done[0].label.rpartition("/")[2] if len(done) == 1 else many(len(done), "thing" if any(item.folder for item in done) else "file")
        self._say(note=f"Deleted: {what}. {amount(freed)} have been freed.")
