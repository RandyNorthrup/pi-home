"""What an app needs is read before somebody starts it, and never in the way of anybody."""

import errno
import json
import mmap
import os
from pathlib import Path
import subprocess
import sys
import threading
from types import SimpleNamespace

import pytest

from pi_home import ahead
from pi_home.ahead import GRID, Ahead

linux = pytest.mark.skipif(sys.platform != "linux", reason="only Linux says what is in memory")
KB = 1 << 10


class Clock:
    now = 1000.0

    def __call__(self):
        return self.now


@pytest.fixture
def card(tmp_path, monkeypatch):
    """A folder with two apps and their lists. ``card.read`` is what comes from the card: [(name, from, bytes)]"""
    read, opened, ranks = [], {}, []

    def take(line, rooms, at, how=0):
        read.append((opened[line], at, len(rooms[0])))
        if card.after:
            card.after(len(read))
        return len(rooms[0])

    def start(path, how):
        opened[len(opened) + 100] = Path(path).name
        return len(opened) + 99
    monkeypatch.setattr(ahead.os, "open", start)
    monkeypatch.setattr(ahead.os, "close", lambda line: opened.pop(line) and None)
    for name, value in {"preadv": take, "posix_fadvise": lambda *_: None, "POSIX_FADV_RANDOM": 1, "O_CLOEXEC": 0}.items():
        monkeypatch.setattr(ahead.os, name, value, raising=False)
    monkeypatch.setattr(ahead, "rank", ranks.append)
    monkeypatch.setattr(ahead, "free", lambda: card.free)
    (tmp_path / "lists").mkdir()

    def app(name, *parts):
        file = tmp_path / f"{name}.so"
        file.write_bytes(b"x" * 1000)
        (tmp_path / "lists" / f"{name}.json").write_text(json.dumps({"form": ahead.FORM, "files": [[str(file), ahead._mark(file), list(parts)]]}))
        return SimpleNamespace(id=name, name=name.title(), folder=tmp_path)
    card = SimpleNamespace(read=read, opened=opened, ranks=ranks, app=app, folder=tmp_path / "lists", after=None, free=900 << 20, clock=Clock(), low=False)
    card.ahead = Ahead(low=lambda: card.low, clock=card.clock, folder=card.folder)
    yield card
    card.ahead._left = None     # a file that is still being read is closed here, and not some time during another test


def turn(card, seconds=0.0):
    card.clock.now += seconds
    card.ahead.turn()


def test_a_tile_that_is_chosen_for_a_moment_is_read_in_order_and_once(card):
    app = card.app("one", [0, 600 * KB], [GRID * 40, GRID])
    card.ahead.choose(app)
    turn(card, ahead.STEADY - 0.1)
    assert not card.read
    turn(card, 0.2)
    assert card.read == [("one.so", 0, 256 * KB), ("one.so", 256 * KB, 256 * KB), ("one.so", 512 * KB, 88 * KB), ("one.so", GRID * 40, GRID)]
    assert card.ranks == [ahead.IDLE] and not card.opened
    turn(card, 60)
    card.ahead.choose(SimpleNamespace(id="one", name="One", folder=None))       # the same app, after the store was busy with another one
    turn(card, 60)
    assert len(card.read) == 4


def test_it_goes_on_where_it_was(card):
    one, two = card.app("one", [0, 1024 * KB]), card.app("two", [0, 256 * KB])
    card.ahead.choose(one)
    card.after = lambda count: card.ahead.choose(two) if count == 2 else None
    turn(card, 2)
    assert len(card.read) == 2, "somebody looks at another tile now"
    turn(card, 2)
    assert card.read[2:] == [("two.so", 0, 256 * KB)]
    card.after = lambda count: setattr(card, "low", count == 4)
    card.ahead.choose(one)
    turn(card, 2)
    assert card.read[3:] == [("one.so", 0, 256 * KB)], "the power is too low"
    turn(card, 2)
    assert len(card.read) == 4
    card.after, card.low = None, False
    card.ahead.choose(one, busy=True)
    turn(card, 2)
    assert len(card.read) == 4, "the store needs the card"
    card.ahead.choose(one)
    turn(card)
    assert card.read[4:] == [("one.so", at * 256 * KB, 256 * KB) for at in (1, 2, 3)]


def test_after_the_press_the_rest_comes_at_once_and_nothing_else(card):
    one, two = card.app("one", [0, 1024 * KB]), card.app("two", [0, 256 * KB])
    card.ahead.choose(one)
    card.after = lambda count: card.ahead.play(one, 1) if count == 1 else None
    turn(card, 2)
    assert len(card.read) == 4, "it does not even pause for the press"
    card.low = True                     # the app itself needs all of this anyway
    card.ahead.rest()
    card.ahead.play(two, 1)
    card.after = None
    turn(card)
    assert card.read[4:] == [("two.so", 0, 256 * KB)] and card.ranks[-1] == ahead.NORMAL
    card.ahead.choose(one)
    turn(card, 30)
    assert len(card.read) == 5, "another app is on"


def test_others_see_whether_it_reads_and_can_have_it_read_again(card):
    one, seen = card.app("one", [0, 600 * KB]), []
    assert not card.ahead.reading
    card.after = lambda _: seen.append(card.ahead.reading)
    card.ahead.choose(one)
    turn(card, 5)
    assert seen == [True] * 3 and not card.ahead.reading
    turn(card, 5)
    assert len(card.read) == 3
    card.ahead.forget()             # something else has filled the memory
    turn(card)
    assert len(card.read) == 6

    def away(count):
        card.low = True             # the power gets too low in the middle
    card.after = away
    card.ahead.forget()
    turn(card)
    assert len(card.read) == 7 and not card.ahead.reading
    card.low = False
    assert card.ahead.reading       # it goes on at once
    card.ahead.choose(None)
    assert not card.ahead.reading   # half read, but nobody waits for it any more


def test_so_much_memory_stays_free(card):
    app = card.app("one", [0, 1024 * KB])
    card.free = ahead.ROOM + 600 * KB
    card.ahead.choose(app)
    turn(card, 2)
    assert len(card.read) == 2
    card.ahead.rest()
    card.free = ahead.ROOM - 1
    card.ahead.choose(app)
    turn(card, 2)
    assert len(card.read) == 2


def test_after_the_power_came_the_app_that_was_used_last_is_read(card):
    one, two = card.app("one", [0, 256 * KB]), card.app("two", [0, 256 * KB])
    card.ahead.play(two, 1)
    turn(card)
    fresh = Ahead(clock=card.clock, folder=card.folder)
    fresh.know([one, two])
    card.read.clear()
    fresh.choose(None)
    card.clock.now += ahead.AWAKE - 1
    fresh.turn()
    assert not card.read
    card.clock.now += 2
    fresh.turn()
    assert card.read == [("two.so", 0, 256 * KB)]


@pytest.mark.parametrize("spoil", [
    lambda list, file: file.write_bytes(b"y" * 1001), lambda list, file: file.unlink(), lambda list, file: list.write_text("{half"), lambda list, file: list.write_text('{"form": 0, "files": []}'),
    lambda list, file: list.write_text(json.dumps({"form": ahead.FORM, "files": [[str(file), ahead._mark(file), [[-5, 7]]]]})), lambda list, file: list.unlink(),
])
def test_a_list_for_other_files_is_no_list(card, spoil, monkeypatch):
    app, learned = card.app("one", [0, 256 * KB]), []
    monkeypatch.setattr(card.ahead, "learn", lambda app, number: learned.append((app.id, number)))
    spoil(card.folder / "one.json", card.folder.parent / "one.so")
    card.ahead.choose(app)
    turn(card, 2)
    assert not card.read
    card.ahead.play(app, 77)
    for _ in range(3):
        turn(card, 5)
    assert not learned, "it still starts"
    turn(card, ahead.GROWN)
    turn(card, ahead.GROWN)
    assert learned == [("one", 77)] and not card.read


def test_an_app_that_ends_during_a_look_does_no_harm(card, monkeypatch):
    app, looks = card.app("one", [0, 256 * KB]), []
    (card.folder / "one.json").unlink()
    monkeypatch.setattr(ahead, "family", lambda number: [number])
    monkeypatch.setattr(ahead, "used", lambda numbers, folder: looks.append(numbers) or {str(card.folder.parent / "one.so"): {0}})
    monkeypatch.setattr(ahead, "LEAST", 1)
    card.ahead.play(app, 7)
    turn(card)

    def late():
        card.ahead.clock = card.clock
        card.ahead.rest()               # just now, in the other thread
        return card.clock.now
    monkeypatch.setattr(card.ahead, "clock", late)
    monkeypatch.setattr(card.ahead, "_next", lambda: app)
    turn(card, ahead.GROWN + 1)
    assert card.ahead._playing is None and looks and not (card.folder / "one.json").exists(), "nobody knows whether that was all"


def test_a_full_card_is_no_trouble(card, monkeypatch, caplog):
    app = card.app("one", [0, 256 * KB])
    (card.folder / "one.json").unlink()
    write = Path.write_text

    def full(self, text, **how):
        write(self, text[: len(text) // 2], **how)
        raise OSError(errno.ENOSPC, "No space left on device")
    monkeypatch.setattr(Path, "write_text", full)
    monkeypatch.setattr(ahead, "family", lambda number: [number])
    monkeypatch.setattr(ahead, "used", lambda numbers, folder: {str(card.folder.parent / "one.so"): {0}})
    monkeypatch.setattr(ahead, "LEAST", 1)
    monkeypatch.setattr(card.ahead._bell, "wait", lambda seconds: card.ahead._playing[2] + 100 > card.clock.now or card.ahead.close())
    looks = []
    monkeypatch.setattr(card.ahead, "turn", lambda turn=card.ahead.turn: (looks.append(1), setattr(card.clock, "now", card.clock.now + 20), turn()))
    card.ahead.play(app, 7)
    caplog.set_level("INFO")
    card.ahead._work()
    assert len(looks) > 3 and "No space left" in caplog.text, "it goes on after that"
    assert [file.name for file in card.folder.iterdir()] == ["last"], "nothing that is half done stays there"


def test_with_a_list_there_is_nothing_to_learn(card, monkeypatch):
    app = card.app("one", [0, 256 * KB])
    monkeypatch.setattr(card.ahead, "learn", None)
    card.ahead.play(app, 1)
    for _ in range(4):
        turn(card, ahead.GROWN)
    assert len(card.read) == 1


# -- what is in memory ------------------------------------------------------------------------------------
@linux
def test_which_parts_of_which_files_belong_to_an_app(tmp_path, monkeypatch):
    system, own, private = tmp_path / "usr/lib/a b.so", tmp_path / "app/x.so", tmp_path / "home/secret.db"
    proc, page = tmp_path / "proc", mmap.PAGESIZE
    each = GRID // page
    # number: its parent, and [(file, first page in the file, which of the pages from there on are in memory)]
    facts = {10: (1, [(system, 0, [1] + [0] * (3 * each)), (private, 0, [1])]), 11: (10, []), 12: (11, [(system, 2 * each - 1, [0, 1, 0]), (own, 5, [0, 0])]), 13: (1, [(own, 0, [1])]), 14: (10, [(system, 0, [1])])}
    for number, (parent, maps) in facts.items():
        (proc / str(number)).mkdir(parents=True)
        (proc / str(number) / "stat").write_text(f"{number} (a) b) S {parent} 1 1")
        lines, marks, at = ["7000-8000 rw-p 00000000 00:00 0 ", "7000-8000 rw-p 00000000 00:00 0    [heap]"], bytearray(8 * 100), 9
        for file, first, there in maps:
            lines.append(f"{at * page:x}-{(at + len(there)) * page:x} r-xp {first * page:08x} b3:02 99    {file}")
            for mark in there:
                marks[at * 8:at * 8 + 8] = (mark << 63 | 77).to_bytes(8, "little")
                at += 1
        (proc / str(number) / "maps").write_text("\n".join(lines))
        (proc / str(number) / "pagemap").write_bytes(marks)
    (proc / "14/pagemap").unlink()          # it belongs to somebody else
    assert sorted(ahead.family(10, proc=proc)) == [10, 11, 12, 14]
    monkeypatch.setattr(ahead, "SYSTEM", (f"{tmp_path}/usr/",))
    assert ahead.used([10, 11, 14, 12], tmp_path / "app", proc=proc) == {str(system): {0, 2}, str(own): set()}, "what an app stores is nobody's business"


@pytest.mark.parametrize(("pieces", "found"), [
    ({0, 1, 2, 5}, [[0, 3 * GRID], [5 * GRID, 100]]), (set(), []), ({5}, [[5 * GRID, 100]]), (set(range(6)), [[0, 5 * GRID + 100]]), ({4, 6, 7}, [[4 * GRID, GRID]]),
])
def test_pieces_beside_each_other_become_one_part(pieces, found):
    assert ahead.parts(pieces, 5 * GRID + 100) == found


@linux
def test_an_app_is_learned_and_read_with_the_real_system(tmp_path):
    folder = tmp_path / "app"
    folder.mkdir()
    for name in "data.bin", "rest.bin":
        (folder / name).write_bytes(os.urandom(4 << 20))
    child = subprocess.Popen([sys.executable, "-c", "import mmap, sys, time; f = open('data.bin', 'rb'); m = mmap.mmap(f.fileno(), 0, prot=mmap.PROT_READ); sum(m[::4096]); print('on', flush=True); time.sleep(60)"],
                             cwd=folder, stdout=subprocess.PIPE)
    try:
        child.stdout.readline()
        app, here = SimpleNamespace(id="real", name="Real", folder=folder), Ahead(folder=tmp_path / "lists")
        here.play(app, child.pid)
        assert here.learn(app, child.pid)
    finally:
        child.kill()
        child.wait()
        child.stdout.close()
    found = dict(here._parts(app))
    assert any("python" in path for path in found)
    assert found[str(folder / "data.bin")] == [[0, 4 << 20]] and str(folder / "rest.bin") not in found
    here.rest()
    here._begun = here._since = -1000.0
    ahead_free, ahead.free = ahead.free, lambda: 1 << 30
    try:
        thread = threading.Thread(target=here.turn)
        thread.start()
        thread.join(30)
    finally:
        ahead.free = ahead_free
    assert here._done == {"real"}


@linux
def test_the_rank_for_the_card_goes_down_and_up_again():
    def now():
        return subprocess.run(["ionice", "-p", str(threading.get_native_id())], capture_output=True, text=True, check=True).stdout
    seen = []

    def work():
        for value in ahead.IDLE, ahead.NORMAL:
            ahead.rank(value)
            seen.append(now().strip())
    thread = threading.Thread(target=work)
    thread.start()
    thread.join()
    assert seen == ["idle", "best-effort: prio 4"]
