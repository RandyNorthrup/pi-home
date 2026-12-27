"""Adding up folders, and only looking again at what has changed."""

import os

import pytest

from pi_home import scales
from pi_home.scales import Scales, Stopped, Weight

NOW = 2_000_000_000.0


def put(path, size=100, old=True):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"x" * size)
    if old:
        for one in path, path.parent:
            os.utime(one, (NOW - 1e6, NOW - 1e6))
    return path


@pytest.fixture()
def place(tmp_path, monkeypatch):
    """A folder with many files, one with few, and scales that count how many files they look at."""
    monkeypatch.setattr(scales, "weight", lambda facts: facts.st_size)
    place = tmp_path / "place"
    for number in range(100):
        put(place / "many" / f"game {number}")
    put(place / "few" / "database", 1000)
    return place


@pytest.fixture()
def table():
    looked = []
    table = Scales(lambda: looked.append(1), odd=lambda name: name.startswith(".part"), clock=lambda: NOW)
    table.looked = looked
    return table


def test_everything_in_a_folder_and_what_does_not_count(place, table):
    assert table.weigh(place) == Weight(11_000, 101)
    assert table.weigh(place, without=[place / "many"]) == Weight(1000, 1)
    assert table.weigh(place / "few" / "database") == Weight(1000, 1) and table.weigh(place / "none") == Weight()
    assert Weight(1, 2) + Weight(3, 4) == Weight(4, 6)


def test_the_second_time_only_folders_are_looked_at(place, table):
    table.weigh(place)
    before = len(table.looked)
    assert table.weigh(place) == Weight(11_000, 101) and len(table.looked) - before < 10
    put(place / "many" / "one more", 50, old=False)
    assert table.weigh(place) == Weight(11_050, 102), "one has come"


def test_a_database_that_grows_is_seen(place, table):
    table.weigh(place)
    with open(place / "few" / "database", "ab") as file:
        file.write(b"x" * 500)
    os.utime(place / "few", (NOW - 1e6, NOW - 1e6))
    assert table.weigh(place / "few") == Weight(1500, 1), "the folder has not changed, but the file has"


def test_a_film_that_is_still_being_copied_is_seen(place, table):
    film = put(place / "many" / "film", 10)
    os.utime(film, (NOW - 5, NOW - 5))
    os.utime(place / "many", (NOW - 1e6, NOW - 1e6))
    table.weigh(place / "many")
    with open(film, "ab") as file:
        file.write(b"x" * 990)
    os.utime(place / "many", (NOW - 1e6, NOW - 1e6))
    assert table.weigh(place / "many") == Weight(11_000, 101)


def test_what_is_known_is_there_at_once_and_after_a_start(place, table, tmp_path):
    put(place / "many" / ".part of a film")
    assert table.weigh(place, ask=False) is None, "nobody has looked yet"
    table.begin()
    known = table.weigh(place)
    table.end()
    table.save(tmp_path / "kept" / "sizes")
    again = Scales(clock=lambda: NOW)
    again.load(tmp_path / "kept" / "sizes")
    before = again.known
    assert again.weigh(place, ask=False) == known and again.known == before and not again.changed
    assert again.odd_ones() == [os.path.join(place, "many", ".part of a film")]
    assert os.listdir(tmp_path / "kept") == ["sizes"]


@pytest.mark.parametrize("text", ["", "x", "1\n{", "1\n[]\n", "1\n[1,2,3]\n", '1\n["a","b",1,1,[],true,[]]\n', '1\n["a",1,1,1,5,true,[]]\n', "\0\0"])
def test_a_broken_file_is_no_trouble(tmp_path, table, text):
    (tmp_path / "sizes").write_text(text)
    table.load(tmp_path / "sizes")
    assert table.known == {}


def test_folders_that_are_gone_are_forgotten_and_everything_is_looked_at_once_a_week(place, table):
    table.begin()
    table.weigh(place)
    table.end()
    assert len(table.known) == 3
    (place / "few" / "database").unlink()
    (place / "few").rmdir()
    table.begin()
    assert table.weigh(place) == Weight(10_000, 100)
    table.end()
    assert len(table.known) == 2
    table.clock = lambda: NOW + scales.AGE + 1
    table.begin()
    assert not table.known


def test_something_more_important_can_stop_it(place, table):
    def stop():
        raise Stopped
    table.breath = stop
    with pytest.raises(Stopped):
        table.weigh(place)


def test_links_are_not_followed(place, table, link):
    link(place / "few" / "link", place / "many")
    link(place / "few" / "round", place)
    assert table.weigh(place / "few").files == 3
    link(place / "other", place / "many")
    assert table.weigh(place / "other").files == 1, "only the link itself"
