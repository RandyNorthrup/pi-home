#!/usr/bin/env python3
"""What it costs to know how much room everything takes: with 20,000 files, and beside the picture.

    python3 scripts/bench_storage.py                takes about a minute, and needs no display
    python3 scripts/bench_storage.py --files 500    with fewer files

Everything is in a temporary folder with invented files, and nothing real is touched. The files
have one byte each, because their size changes nothing. The folders are like those of somebody
with many games: most files are in folders of 500, and one folder has 5,000 of them.

"works" is the time of the processor. "takes" is longer, because the thread rests four times as
long as it works, so that the picture has the processor. A Raspberry Pi 3 is about ten times
slower than a PC, and its card needs its time as well: Linux has to ask it for every file.
"""

import argparse
import os
from pathlib import Path
import sys
import tempfile
import time
import tracemalloc
from types import SimpleNamespace

import bench_home as bench
import pygame

from pi_home import clean, files, gl, packages, settings, storage, store
from pi_home.storage import Storage

FOLDER, FLAT = 500, 4           # files in a folder, and which part of all files is in a single one
OLD = 86_400                    # seconds since anything has changed
MOST = 60.0                     # seconds for frames beside the thread


def fill(place, count):
    """Files of somebody with many games. Returns the largest folder."""
    old, flat = time.time() - OLD, count // FLAT
    folders = [(place / "Games" / "All of them", flat), *((place / "Games" / f"Console {number}", min(FOLDER, count - flat - number * FOLDER)) for number in range(-(-(count - flat) // FOLDER)))]
    for folder, many in folders:
        folder.mkdir(parents=True)
        for number in range(many):
            file = folder / f"A game with a name of its own ({number:05}).bin"
            file.write_bytes(b"x")
            os.utime(file, (old, old))
        os.utime(folder, (old, old))
    return folders[0][0]


def world(folder):
    """A home folder of its own for everything that looks for one."""
    home = folder / "home"
    home.mkdir()
    Path.home = lambda: home
    store.CACHE, settings.FILE = folder / "cache" / "store", folder / "settings.json"
    packages.HELPER, packages.LIST, clean.DEBS, clean.LOGS = str(folder / "helper"), folder / "packages", folder / "archives", folder / "log"
    os.environ |= {"RUNTIME_DIRECTORY": str(folder), "PI_HOME_APPS": str(folder / "apps" / "*")}
    os.environ.pop("PI_HOME_FILES", None)
    return home


def card(folder):
    """The thread, not started yet."""
    own = files.Files()
    own.prepare([])
    shop = SimpleNamespace(now=store.Now(), home=folder / "pi-home", rooms=set(), holds=lambda _number: False, sweep=lambda: None)
    return Storage(shop, own)


def tell(name, began, worked, more=""):
    print(f"{name:52}{time.perf_counter() - began:9.2f}{time.thread_time() - worked:9.2f}   {more}")


def count(pi):
    pi._looked, pi._wanted = -1e9, True
    pi.step()


def times(folder, home, flat):
    print(f"{'COUNTING, in seconds':52}{'takes':>9}{'works':>9}")
    pi, file = card(folder), Storage._file()
    pi._due = 1e12
    pi.begin()
    for name, change in (("the first time", None), ("again, nothing has changed", None), ("again, one file has come", lambda: (home / "Files" / "Games" / "Console 0" / "new.bin").write_bytes(b"x")), ("again, one has come into the largest folder", lambda: (flat / "new.bin").write_bytes(b"x"))):
        if change is not None:
            change()
        began, worked = time.perf_counter(), time.thread_time()
        count(pi)
        tell(name, began, worked, f"{sum(thing.files for thing in pi.now.things):,} files" if name == "the first time" else "")
    for name in "Games/All of them", "Games":
        began, worked = time.perf_counter(), time.thread_time()
        pi.open(name)
        pi.step()
        tell(f"looking into {name}", began, worked, f"{pi.now.listings[name].count:,} things")
    pi._scales.save(file)
    began, worked = time.perf_counter(), time.thread_time()
    after = card(folder)
    after.begin()
    tell("after a start: what is remembered", began, worked, f"{file.stat().st_size / 1000:.1f} KB on the card, for {len(after._scales.known)} folders")


def memory(folder):
    tracemalloc.start()
    pi = card(folder)
    pi._due = 1e12
    count(pi)
    now, most = tracemalloc.get_traced_memory()
    print(f"\nmemory: {now / 1000:.0f} KB stay, {most / 1000:.0f} KB at most while it counts")
    tracemalloc.stop()


def frames(folder):
    """Sixty frames a second, while the thread counts everything for the first time."""
    print(f"\n{'FRAMES BESIDE THE THREAD, in ms':44}{'best 10%':>9}{'median':>9}{'95%':>9}{'worst':>9}{'late':>8}")
    for name, opened, counting in (("the home screen, nothing is counted", False, False), ("the home screen, it counts", False, True), ("the list, nothing is counted", True, False), ("the list, it counts", True, True)):
        Storage._file().unlink(missing_ok=True)
        pi, found = card(folder), []
        pi._due = 1e12
        pi.look, look = (lambda: None), pi.look
        pi.begin()
        if not counting:
            pi._count()
        screen = bench.home(folder, storage=pi)

        def draw(screen=screen, found=found):
            began = time.perf_counter()
            screen.pads.idle = 0.0
            screen.frame(1 / 60)
            screen.pen.finish()
            found.append((time.perf_counter() - began) * 1000)
            return began

        for _ in range(bench.WARM):
            draw()
        if opened:
            screen.storing.from_settings()
            draw()
        found.clear()
        if counting:
            look()
        pi.start()
        until = time.perf_counter() + (MOST if counting else 5.0)
        while time.perf_counter() < until and not (counting and pi.now.known):
            time.sleep(max(0.0, draw() + 1 / 60 - time.perf_counter()))
        pi.close()
        pi.join()
        screen.close()
        bench.tell(name, sorted(found), sum(one > 1000 / 60 for one in found))


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--files", type=int, default=20_000)
    options = parser.parse_args()
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as name:
        folder = Path(name).resolve()
        home = world(folder)
        gl.open_context, pygame.display.flip = bench.without_graphics, lambda: None
        storage.log.setLevel("ERROR")
        print(f"Python {sys.version.split()[0]} on {sys.platform}. Making {options.files:,} files ...\n", flush=True)
        flat = fill(home / "Files", max(FLAT, options.files))
        times(folder, home, flat)
        memory(folder)
        frames(folder)


if __name__ == "__main__":
    main()
