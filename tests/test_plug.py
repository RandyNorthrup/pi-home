"""Whatever somebody does with apps and files: after "done" it is on the card, and before that the old version still works."""

import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

import pytest

from pi_home import apps, files as files_module, share, store
from pi_home.files import Files
from tests.plug import plug     # noqa: F401  a fixture
from tests.test_files import piece
from tests.test_store import LIST, do, look, pi, shop     # noqa: F401  fixtures

linux = pytest.mark.skipif(sys.platform != "linux", reason="Git takes minutes for this on Windows, and two folders cannot change places in one step there")
PROGRAM = "print('racing')\n" * 40


def put_back(kept, place):
    store._clear(place)
    kept.mkdir(exist_ok=True)
    shutil.copytree(kept, place, symlinks=True)


def whole(folder):
    """The version of an app if nothing of it is missing."""
    mine = store.examine("racing", "Racing", folder)
    assert mine.kind == "store", "something is missing, or is not what the store has sent"
    assert subprocess.run([sys.executable, "-I", folder / "racing.py"], capture_output=True, check=True).stdout
    return json.loads((folder / "pi-home.json").read_text())["about"]


@pytest.mark.parametrize(("what", "way"), [("install", "one after the other"), pytest.param("update", "one after the other", marks=linux), pytest.param("update", "at once", marks=linux), ("remove", "one after the other")])
def test_after_a_power_cut_an_app_is_whole(shop, pi, plug, tmp_path, monkeypatch, what, way):       # noqa: F811
    if way != "at once":
        monkeypatch.setattr(store, "_exchange", lambda *_: False)
    plug.looks = {"log", "get-url", "status", "stash", "rev-list", "rev-parse"}
    place, kept, target = tmp_path / "apps", tmp_path / "kept", tmp_path / "apps" / "racing"
    shop.publish("racing", "1.0.0", about="1", files={"racing.py": PROGRAM, "one/two.txt": "x"})
    look(pi)
    if what != "install":
        do(pi, ("get", "racing"))
        shutil.copytree(place, kept, symlinks=True)
    if what == "update":
        shop.publish("racing", "1.1.0", 2000, about="2", files={"racing.py": PROGRAM * 2, "one/two.txt": "y"})
        look(pi)
    before, after = {"install": ("", "1"), "update": ("1", "2"), "remove": ("1", "")}[what]

    def run(step=None):
        """Start again with what was there, and pull the plug before this step. Returns the version that is there then."""
        put_back(kept, place)
        started = store.Store(place, home=pi.home, address=LIST)
        started.begin()
        with plug.out(step):
            do(started, ("remove" if what == "remove" else "get", "racing"))
        if step is not None:
            assert not [file for file in plug.forget() if target in file.parents], plug.steps[-1]
            store.tidy(place)
        found = whole(target) if target.exists() else ""
        assert [app.id for app in apps.find()] == (["racing"] if found else []) and os.listdir(place) == (["racing"] if found else [])
        return found
    assert run() == after and plug.done
    assert not plug.open() and not plug.named(), "it said done, and these are not on the card yet"
    steps = plug.steps
    swap = steps.index("os.sync") if "os.sync" in steps[:-1] else 0
    first = swap if way == "at once" or os.name == "nt" else 0       # until then both ways are the same, and on Windows Git takes long to start
    seen = [run(step) for step in range(first, len(steps))]
    assert seen == sorted(seen, key=[before, after].index) and seen[0] == before, "either of them, and once the new one is there it stays"


def test_what_the_store_knows_and_a_password_are_on_the_card(shop, pi, plug, tmp_path):       # noqa: F811
    shop.publish("racing", "1.0.0")
    with plug.out():
        look(pi)
        share.Share(tmp_path / "share.json")._keep("secret")
    assert plug.done and pi.now.offers and not plug.open()
    assert len(list(store.CACHE.iterdir())) == 3 and (tmp_path / "share.json").exists()


@pytest.mark.parametrize("how", ["ask", "replace", "both"])
def test_after_a_power_cut_a_sent_file_is_whole(plug, how):       # noqa: F811
    folder, old, new = Path.home() / "Files" / "Movies", b"old" * 1000, b"new" * 90_000
    step = 0
    while True:
        files = Files()
        files.prepare([])
        for file in folder.iterdir():
            file.unlink()
        if how != "ask":
            (folder / "Film.mkv").write_bytes(old)
        with plug.out(step):
            start = files.begin("Movies", "Film.mkv", len(new), 1, **({} if how == "ask" else {"how": how}))
            half = len(new) // 2
            piece(files, start["id"], 0, new[:half])
            piece(files, start["id"], half, new[half:])
        if plug.done:
            break
        plug.forget()
        there = {file.name: file.read_bytes() for file in folder.iterdir() if not file.name.startswith(".")}
        assert set(there.values()) <= {old, new} and (how == "ask" or old in there.values() or how == "replace" and new in there.values()), plug.steps[-1]
        step += 1
    assert not plug.open() and step > 3
    assert {file.read_bytes() for file in folder.iterdir()} == ({new} if how != "both" else {old, new})


def test_after_a_power_cut_a_file_has_its_old_name_or_the_new_one(plug, monkeypatch):       # noqa: F811
    folder, film, step, kept = Path.home() / "Files" / "Movies", b"film" * 1000, 0, []
    monkeypatch.setattr(files_module, "_sync", lambda path: kept.append((path, sorted(os.listdir(path)))))
    while True:
        files = Files()
        files.prepare([])
        store._clear(folder)
        folder.mkdir()
        (folder / "Film.mkv").write_bytes(film)
        with plug.out(step):
            assert files.make("Movies", "Old ones") == "Old ones" and files.rename("Movies", "Film.mkv", "Best film") == "Best film.mkv"
        assert not plug.forget()
        assert [file.read_bytes() for file in folder.iterdir() if file.is_file()] == [film]
        if plug.done:
            break
        step += 1
    assert step == 2 and sorted(os.listdir(folder)) == ["Best film.mkv", "Old ones"]
    assert kept[-2:] == [(folder, ["Film.mkv", "Old ones"]), (folder, ["Best film.mkv", "Old ones"])], "both names are on the card before it says done"
