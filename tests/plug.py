"""Somebody pulls the plug, at any moment.

Every change of the disk is a step. ``Plug`` stops a program right before one of them, and nothing that it
still wants to do happens. Then the card forgets what was not on it yet: a file that nobody has synced is empty.
That is how ext4 does it. It never mixes up the order of new names, so those that were given stay.
"""

import os
from pathlib import Path
import sys

import pytest

NAMES = {"os.rename": 2, "os.link": 2, "os.symlink": 2, "os.mkdir": 1, "os.truncate": 1}    # what changes the disk, and how many places it names
GOES = "os.remove", "os.rmdir", "shutil.rmtree"
_now = None             # the plug that is in use


class Cut(BaseException):
    """Nothing that a program does about mistakes helps against this."""


class Plug:
    """``with plug.out(step):`` runs until this step, or to the end. ``done`` then says which of the two it was, and ``steps`` what they did."""

    def __init__(self, folder, monkeypatch):
        self.folder, self.steps, self.done, self._until, self._gone, self._safe, self._going = Path(os.path.realpath(folder)), [], False, None, False, set(), 0
        self.looks = set()          # words of commands that change nothing. They are no step
        real = os.fsync

        def fsync(number):
            real(number)
            self._safe.add(_mark(os.fstat(number)))
        monkeypatch.setattr(os, "fsync", fsync)
        monkeypatch.setattr(os, "sync", self.sync, raising=False)

    def sync(self):
        if _now is self:
            self._step("os.sync")
        self._safe |= {_mark(os.lstat(file)) for file in self._files()}

    def out(self, step=None):
        self._until = step
        return self

    def __enter__(self):
        global _now
        self.steps, self.done, self._gone, self._going = [], False, False, 0
        self._safe = {_mark(os.lstat(file)) for file in self._files()}
        _now = self
        return self

    def __exit__(self, kind, *_):
        global _now
        _now, self.done = None, kind is None and not self._gone
        return kind is Cut

    def open(self):
        """The files that are not on the card yet."""
        return [file for file in self._files() if os.lstat(file).st_size and _mark(os.lstat(file)) not in self._safe]

    def named(self):
        """The new names that may not be on the card yet."""
        last = max((number for number, step in enumerate(self.steps) if step == "os.sync"), default=-1)
        return [step for step in self.steps[last + 1:] if step.startswith(("os.rename", "os.link"))]

    def forget(self, but=""):
        """The card after the cut. Returns the files that are empty now. ``but``: the name of one that has reached the card, because they do not go there in any order."""
        lost = [file for file in self.open() if file.name != but]
        for file in lost:
            file.chmod(0o600)
            os.truncate(file, 0)
        return lost

    def _files(self):
        return [file for file in self.folder.rglob("*") if file.is_file() and not file.is_symlink()]

    def hear(self, event, facts):
        if event in NAMES:
            places = facts[:NAMES[event]]
        elif event in GOES:
            places = facts[:1]
        elif event == "open":
            if isinstance(facts[0], int) or not isinstance(facts[2], int) or not facts[2] & (os.O_WRONLY | os.O_RDWR | os.O_CREAT):
                return
            places = facts[:1]
        elif event == "subprocess.Popen" and not self.looks & set(facts[1].split() if isinstance(facts[1], str) else map(str, facts[1])) or event == "ctypes.dlsym" and facts[1] == "renameat2":
            places = ()
        else:
            return
        if places and not any(self._is_here(place) for place in places):
            return
        self._going = self._going + 1 if event in GOES else 0
        if self._going < 3 or self._gone:       # a folder goes file by file, and there it is always the same
            self._step(f"{event} {' '.join(map(str, places)) or facts[1] if event != 'subprocess.Popen' else facts[1][:6]}")

    def _is_here(self, place):
        try:
            return self.folder in Path(os.path.realpath(os.fsdecode(place))).parents
        except TypeError:           # the number of an open folder: rmtree goes on inside of it
            return True

    def _step(self, what):
        if self._gone or len(self.steps) == self._until:
            self._gone = True
            raise Cut
        self.steps.append(what)


def _mark(facts):
    return facts.st_ino, facts.st_size, facts.st_mtime_ns


def _hear(event, facts):
    if _now is not None:
        _now.hear(event, facts)


sys.addaudithook(_hear)


@pytest.fixture()
def plug(tmp_path, monkeypatch):
    return Plug(tmp_path, monkeypatch)
