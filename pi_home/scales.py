"""How much folders weigh: the room that they take on the card, and how many files they have.

To add up a folder, Linux has to look at every file in it. On an SD card that takes a
minute for some ten thousand of them. So this remembers for each folder what lies directly
in it, and when that has changed. The next time it only asks for the folders themselves,
and looks at files again only where one has come or gone.

A folder does not change when a file in it grows. So folders with few files, such as
those with a database, are always looked at, and so are those in which something has
been written a short while ago: a computer may still be copying a film there.

What is remembered is also in a small file, so that there is something to show right after
a start. Nobody misses that file if it is gone.
"""

from dataclasses import dataclass, field
import json
import logging
import os
import stat
import time

from .files import is_link

log = logging.getLogger(__name__)

FEW = 64                    # files of a folder that are looked at each time
CALM = 900.0                # seconds without a change after which a folder with more files is believed
WHOLE = 1 << 61             # stamps are smaller than this
AGE = 7 * 86_400.0          # seconds after which everything is looked at once more, whatever is remembered


class Stopped(Exception):
    """Something more important has come."""


@dataclass(frozen=True)
class Weight:
    bytes: int = 0
    files: int = 0
    stamp: int = field(default=0, compare=False)        # another one as soon as any file has come, gone or changed, even if the room is the same

    def __add__(self, other):
        return Weight(self.bytes + other.bytes, self.files + other.files, (self.stamp + other.stamp) % WHOLE)


def weight(facts):
    """The room that a file takes. A small one takes more than it has in it, and one with gaps takes less."""
    blocks = getattr(facts, "st_blocks", None)      # Windows does not know them
    return facts.st_size if blocks is None else blocks * 512


def stamp(facts):
    """A number for exactly this content of a file: its length to the byte, and when it was written and changed. The room that it takes is too coarse for that, because a card gives it in pieces of 4096 bytes."""
    return hash((facts.st_size, facts.st_mtime_ns, facts.st_ctime_ns)) % WHOLE


class Scales:
    """For one thread. ``breath`` is called for each file: it lets others work, and may raise Stopped. ``odd`` tells whether somebody wants to know about a file with this name."""

    def __init__(self, breath=lambda: None, odd=lambda _name: False, clock=time.time):
        self.breath, self.odd, self.clock = breath, odd, clock
        self.known = {}         # folder: (when it has changed, bytes, files, names of the folders in it, whether to believe this, names of odd files, stamp of the files)
        self.seen, self.since, self.changed = set(), clock(), False         # since: when everything was looked at

    def weigh(self, path, *, without=(), ask=True, fresh=False):
        """Everything in a folder, or a file. ``without``: folders in it that do not count. With ``ask=False`` only what is remembered counts, and it returns None if that is not all. With ``fresh`` nothing that is remembered counts."""
        without, waiting, size, files, mark = {os.fspath(one) for one in without}, [os.fspath(path)], 0, 0, 0
        while waiting:
            folder = waiting.pop()
            if folder in without:
                continue
            found = self._look(folder, fresh) if ask else self.known.get(folder)
            if found is None:
                if ask:
                    continue
                return None
            size, files, mark = size + found[1], files + found[2], (mark + hash((found[0], found[2], found[6]))) % WHOLE
            waiting += [os.path.join(folder, name) for name in found[3]]
        return Weight(size, files, mark)

    def _look(self, path, fresh=False):
        """What lies directly in a folder. None if it is not there."""
        self.breath()
        try:
            facts = os.lstat(path)
            if not stat.S_ISDIR(facts.st_mode) or is_link(facts):
                return facts.st_mtime_ns, weight(facts), 1, (), False, (), stamp(facts)
            old = self.known.get(path)
            if not fresh and old is not None and old[0] == facts.st_mtime_ns and old[4] and old[2] > FEW:
                self.seen.add(path)
                return old
            found = self._add_up(path, facts)
        except OSError as error:
            log.debug("cannot look at %s: %s", path, error)
            return None
        self.seen.add(path)
        if found != old:
            self.known[path], self.changed = found, True
        return found

    def _add_up(self, path, facts):
        size, files, inside, odd, newest, mark = 0, 0, [], [], facts.st_mtime, 0
        with os.scandir(path) as entries:
            for entry in entries:
                self.breath()
                try:
                    if entry.is_dir(follow_symlinks=False):
                        inside.append(entry.name)
                        continue
                    one = entry.stat(follow_symlinks=False)
                except OSError:
                    continue        # it has gone meanwhile
                size, files, newest, mark = size + weight(one), files + 1, max(newest, one.st_mtime), (mark + stamp(one)) % WHOLE
                if self.odd(entry.name):
                    odd.append(entry.name)
        return facts.st_mtime_ns, size, files, tuple(inside), self.clock() - newest > CALM, tuple(odd), mark

    def odd_ones(self):
        """The files that somebody wants to know about, as far as they are remembered."""
        return [os.path.join(folder, name) for folder, found in self.known.items() for name in found[5]]

    # -- a walk through everything ---------------------------------------------------------
    def begin(self):
        self.seen = set()
        if self.clock() - self.since > AGE:
            self.known, self.since = {}, self.clock()

    def end(self):
        """Forget the folders that are gone."""
        if len(self.known) > len(self.seen):
            self.known, self.changed = {path: found for path, found in self.known.items() if path in self.seen}, True

    # -- the file ------------------------------------------------------------------------------
    def load(self, file):
        try:
            with open(file, encoding="utf-8") as lines:
                self.since = min(self.clock(), float(next(lines)))
                for line in lines:
                    self.breath()
                    path, changed, size, files, inside, calm, odd, mark = json.loads(line)
                    self.known[str(path)] = int(changed), int(size), int(files), tuple(map(str, inside)), calm is True, tuple(map(str, odd)), int(mark)
        except FileNotFoundError:
            pass
        except (OSError, ValueError, TypeError, StopIteration) as error:
            log.warning("cannot read %s: %s", file, error)
            self.known = {}

    def save(self, file):
        """One line for each folder, so that this never holds up others for long."""
        fresh = file.with_suffix(".new")
        try:
            file.parent.mkdir(parents=True, exist_ok=True)
            with open(fresh, "w", encoding="utf-8", newline="\n") as lines:
                lines.write(f"{self.since}\n")
                for path, found in self.known.items():
                    self.breath()
                    lines.write(json.dumps([path, *found]) + "\n")
            fresh.replace(file)
            self.changed = False
        except OSError as error:
            log.warning("cannot keep how much the folders weigh: %s", error)
