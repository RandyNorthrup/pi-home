"""What takes the room on the card, and cleaning it up. The card is made up, the files are real."""

import json
import os
from pathlib import Path
import threading
import time

import pytest

from pi_home import apps, clean, packages, scales, storage, store as stores
from pi_home.files import Files
from pi_home.storage import Storage, limit

GB = 1_000_000_000


class Shop:
    """The part of the store that matters here."""

    def __init__(self, folder):
        self.home, self.rooms, self.busy, self.swept = folder / "pi-home", {folder / "apps"}, (), 0
        self.home.mkdir()
        (self.home / "code").write_bytes(b"x" * 30_000)

    @property
    def now(self):
        return stores.Now(waiting=self.busy)

    def holds(self, number):
        return number in self.busy

    def sweep(self):
        self.swept += 1
        for place in self.rooms:
            stores.tidy(place)


def put(path, size=1000, age=0.0):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(os.urandom(size))
    if age:
        os.utime(path, (time.time() - age, time.time() - age))
    return path


def folder_of_people():
    files = Files()
    files.prepare(apps.find())
    return files


@pytest.fixture()
def card(monkeypatch):
    """[bytes, free ones] of the card."""
    card = [100 * GB, 50 * GB]
    monkeypatch.setattr(storage.shutil, "disk_usage", lambda _path: storage.shutil._ntuple_diskusage(card[0], card[0] - card[1], card[1]))
    return card


@pytest.fixture()
def helper(monkeypatch):
    """The helper of the installer, with what it was asked for. It does what the real one does."""
    asked = []

    def run(what):
        asked.append(what)
        if what == "clean":
            for file in clean.DEBS.glob("*.deb"):
                file.unlink()
        return True
    monkeypatch.setattr(packages, "clean", run)
    Path(packages.HELPER).write_text("")
    return asked


@pytest.fixture()
def pi(tmp_path, install, card):
    """A Raspberry Pi with an app and some films. ``pi.clock[0]`` is the time."""
    folder = install("Arcade", data=[".config/arcade"], cache=[".cache/arcade/covers", ".config/arcade/tmp"], folders=[{"path": "Games", "title": "Games", "types": [".nes"]}, {"path": "Games/Saves", "title": "Saves", "types": [".sav"]}])
    put(folder / "code", 200_000)
    home = Path.home()
    put(home / ".config" / "arcade" / "save", 50_000)
    put(home / ".config" / "arcade" / "tmp" / "x", 30_000)
    put(home / ".cache" / "arcade" / "covers" / "a.png", 2_000_000)
    put(home / "Files" / "Games" / "big.nes", 700_000)
    put(home / "Files" / "Games" / "small.nes", 10_000)
    put(home / "Files" / "Games" / "Many" / "one.nes", 90_000)
    put(home / "Files" / "Games" / "Many" / "two.nes", 5_000)
    put(home / "Files" / "Games" / "Saves" / "a.sav", 7_000)
    put(home / "Files" / "notes.txt", 400)
    clock = [1000.0]
    pi = Storage(Shop(tmp_path), folder_of_people(), clock=lambda: clock[0])
    pi.clock, pi.home = clock, home
    pi.begin()
    return pi


def do(pi, *orders):
    """Order something, and wait for it and for the look at the card behind it."""
    for act, *words in orders:
        getattr(pi, act)(*words)
    pi.step()
    while pi._orders or pi._wanted and not pi.playing:
        pi.step()
    return pi.now


def look(pi):
    pi._looked = -1e9
    return do(pi, ("look",))


def names(listing):
    return [item.name for item in listing.items]


def test_everything_has_its_line(pi):
    assert not pi.now.known and not pi.now.things and pi.now.free == 50 * GB, "how much is free is known at once"
    now = look(pi)
    assert now.known and [(thing.kind, thing.name) for thing in now.things] == [
        ("app", "Arcade"), ("folder", "Games"), ("home", "Pi Home"), ("folder", "Saves"), ("rest", "Other files"), ("folder", "Movies"), ("folder", "Music"), ("folder", "Pictures")]
    arcade, games, _, saves, rest, *_ = now.things
    assert arcade.code >= 200_000 and 50_000 <= arcade.data < 60_000 and 2_030_000 <= arcade.cache < 2_050_000 and arcade.size == arcade.code + arcade.data
    assert games.files == 4 and games.size >= 805_000 and (saves.files, rest.files) == (1, 1), "a folder of an app in another one counts only once"
    assert sum(now.parts) == now.total == 100 * GB and now.parts[4] == now.free and all(part >= 0 for part in now.parts)
    assert now.thing("folder", "Games") is games and now.thing("folder", "x") is None


def test_things_that_take_the_same_room_have_a_fixed_order(pi, blocks):
    things = [storage.Thing(kind, number, name, 4096) for kind, number, name in (("home", "pi-home", "Pi Home"), ("rest", "", "Other files"), ("folder", "arcade", "arcade"), ("app", "arcade", "Arcade"))]
    wanted = ["app:arcade", "folder:arcade", "rest:", "home:pi-home"]
    assert [thing.key for thing in Storage._sorted(things)] == [thing.key for thing in Storage._sorted(things[::-1])] == wanted
    for number, name in enumerate(("c.nes", "B.nes", "a.nes", "small.nes")):
        put(pi.home / "Files" / "Games" / name, 100 + number)
    assert names(do(pi, ("open", "Games")).listings["Games"]) == ["big.nes", "Many", "a.nes", "B.nes", "c.nes", "small.nes"]


def test_what_is_known_is_there_at_once_after_a_restart(pi, tmp_path):
    before = look(pi)
    assert (tmp_path / "sizes").exists()
    again = Storage(pi.store, pi.files, clock=pi._clock)
    again.begin()
    assert again.now.things == before.things and not again.now.known
    (tmp_path / "sizes").write_text("nonsense")
    last = Storage(pi.store, pi.files, clock=pi._clock)
    last.begin()
    assert not last.now.things and look(last).things == before.things


def test_the_card_is_written_to_as_little_as_possible(pi, tmp_path):
    look(pi)
    written = os.stat(tmp_path / "sizes").st_mtime_ns
    (tmp_path / "sizes").unlink()
    for number in range(5):
        put(pi.home / "Files" / "Games" / f"new{number}.nes")
        look(pi)
    assert not (tmp_path / "sizes").exists() and written, "not more than once in ten minutes"
    pi.clock[0] += storage.KEEP + 1
    put(pi.home / "Files" / "Games" / "last.nes")
    look(pi)
    assert (tmp_path / "sizes").exists()
    (tmp_path / "sizes").unlink()
    pi.clock[0] += storage.KEEP + 1
    look(pi)
    assert not (tmp_path / "sizes").exists(), "and only if there is something new"


def test_clearing_the_cache_of_an_app(pi):
    look(pi)
    now = do(pi, ("clear", "arcade"))
    assert now.good and now.note == "2 MB have been freed." and not now.busy and now.thing("app", "arcade").cache < 10_000
    assert (pi.home / ".config" / "arcade" / "save").exists() and (pi.home / ".cache" / "arcade" / "covers").is_dir() and not (pi.home / ".config" / "arcade" / "tmp" / "x").exists()
    assert not do(pi, ("clear", "nothing")).good


def test_the_cache_of_an_app_that_is_on_stays(pi):
    look(pi)
    pi.play("arcade")
    now = do(pi, ("clear", "arcade"))
    assert not now.good and "is on" in now.note and (pi.home / ".cache" / "arcade" / "covers" / "a.png").exists()
    pi.rest()
    pi.store.busy = ("arcade",)
    assert not do(pi, ("clear", "arcade")).good
    pi.store.busy = ()
    assert do(pi, ("clear", "arcade")).good


def test_a_cache_that_belongs_to_somebody_else_stays(pi, install):
    install("Arcade Two", data=[".config/arcade_two"])
    install("Two", cache=[".config/arcade_two/tmp", ".config/arcade_two", ".cache/two"])        # its name is in all of these
    saves = put(pi.home / ".config" / "arcade_two" / "save"), put(pi.home / ".config" / "arcade_two" / "tmp" / "save")
    own = put(pi.home / ".cache" / "two" / "x")
    look(pi)
    do(pi, ("clear", "two"), ("clean",))
    assert all(save.exists() for save in saves) and not own.exists()


@pytest.mark.parametrize("cache", [".", "/", "", "..", "../x", "~", ".cache", ".config", ".local/share", "Files", "Files/Games", "apps", ".ssh", ".config/arcade", ".arcade/../Files"])
def test_a_manifest_that_wants_too_much_frees_nothing(tmp_path, install, card, cache):
    install("Arcade", data=[".config/arcade"], cache=[cache])
    home = Path.home()
    kept = [put(home / name) for name in (".config/arcade/save", "Files/Games/a.nes", ".ssh/id", ".cache/other/x", ".local/share/other/x", "apps/x/y", ".arcade/x")]
    pi = Storage(Shop(tmp_path), folder_of_people())
    pi.begin()
    look(pi)
    assert pi.now.thing("app", "arcade").cache == 0
    do(pi, ("clear", "arcade"), ("clean",))
    assert all(path.exists() for path in kept)


def test_a_folder_shows_its_largest_things_first(pi):
    look(pi)
    listing = do(pi, ("open", "Games")).listings["Games"]
    assert names(listing) == ["big.nes", "Many", "small.nes"] and [item.files for item in listing.items] == [1, 2, 1] and not listing.looking and listing.count == 3
    assert names(do(pi, ("open", "")).listings[""]) == ["notes.txt"], "the folders of apps have their own lines"
    assert names(do(pi, ("open", "Games/Many")).listings["Games/Many"]) == ["one.nes", "two.nes"]
    for wrong in "../", "Games/../..", "Nothing", "/etc", "Games/big.nes":
        assert do(pi, ("open", wrong)).listings[wrong].gone and pi.now.good
    assert len(pi.now.listings) == storage.LISTS


def test_a_folder_with_very_many_files(pi):
    for number in range(storage.ITEMS + 30):
        put(pi.home / "Files" / "Games" / f"{number:03}.nes", 10)
    listing = do(pi, ("open", "Games")).listings["Games"]
    assert len(listing.items) == storage.ITEMS and listing.count == storage.ITEMS + 33 and listing.items[0].name == "big.nes"


@pytest.fixture()
def blocks(monkeypatch):
    """A card gives room in pieces of 4096 bytes, so files of different lengths take the same."""
    for module in scales, storage:
        monkeypatch.setattr(module, "weight", lambda facts: -(-facts.st_size // 4096) * 4096)


def later(path, data, seconds=5):
    """Another content at the same place, some seconds later."""
    then = path.stat().st_mtime_ns + seconds * 10 ** 9
    path.write_bytes(data)
    os.utime(path, ns=(then, then))


@pytest.mark.parametrize("data", [b"another one", b"y" * 10_000], ids=["another length", "the same length"])
def test_another_file_with_the_same_name_that_takes_as_much_room_stays(pi, blocks, data):
    game = put(pi.home / "Files" / "Games" / "small.nes", 10_000 if len(data) > 100 else 1000)
    old = marks(pi, "Games", "small.nes")
    later(game, data)
    now = do(pi, ("erase", "Games", old))
    assert game.read_bytes() == data and not now.good and "changed meanwhile" in now.note
    assert do(pi, ("erase", "Games", marks(pi, "Games", "small.nes"))).good and not game.exists(), "once somebody has seen it, it may go"


@pytest.mark.parametrize("many", [3, 100], ids=["a few files", "so many that they are only looked at once"])
@pytest.mark.parametrize("change", ["another content", "one goes and one comes", "deep inside"])
def test_a_folder_in_which_something_has_changed_stays(pi, blocks, many, change):
    folder, old = pi.home / "Files" / "Games" / "Set", time.time() - 86_400
    for number in range(many):
        put(folder / f"{number}.nes", 1000, age=86_400)
        put(folder / "Deep" / "er" / f"{number}.nes", 1000, age=86_400)
    for one in folder / "Deep" / "er", folder / "Deep", folder:
        os.utime(one, (old, old))
    seen = marks(pi, "Games", "Set")
    assert marks(pi, "Games", "Set") == seen, "nothing has changed, so it is the same one"
    if change == "one goes and one comes":
        (folder / "1.nes").unlink()
        put(folder / "new.nes", 1000)
        os.utime(folder, (old + 5, old + 5))
    else:
        later((folder if change == "another content" else folder / "Deep" / "er") / "1.nes", b"y" * 1000)
    now = do(pi, ("erase", "Games", seen))
    assert not now.good and len(list(folder.rglob("*.nes"))) == 2 * many, "nobody has seen what is in there now"
    assert do(pi, ("erase", "Games", marks(pi, "Games", "Set"))).good and not folder.exists()


def test_what_changes_while_others_are_being_deleted_stays(pi, monkeypatch):
    games = pi.home / "Files" / "Games"
    chosen, delete, gone = marks(pi, "Games", "big.nes", "small.nes"), pi.files.delete, []

    def slowly(folder, name, **more):
        if not gone:
            later(games / ("small.nes" if name == "big.nes" else "big.nes"), b"new")
        gone.append(name)
        delete(folder, name, **more)
    monkeypatch.setattr(pi.files, "delete", slowly)
    now = do(pi, ("erase", "Games", chosen))
    left = [games / name for name in ("big.nes", "small.nes") if (games / name).exists()]
    assert not now.good and "changed meanwhile" in now.note and len(gone) == len(left) == 1 and left[0].read_bytes() == b"new"


def marks(pi, path, *wanted):
    return [item.mark for item in do(pi, ("open", path)).listings[path].items if item.name in wanted]


def test_deleting_files_and_folders(pi):
    look(pi)
    now = do(pi, ("erase", "Games", marks(pi, "Games", "small.nes")))
    assert now.good and now.note.startswith("Deleted: small.nes. ") and names(now.listings["Games"]) == ["big.nes", "Many"] and now.thing("folder", "Games").files == 3
    now = do(pi, ("erase", "Games", marks(pi, "Games", "big.nes", "Many")))
    assert now.note.startswith("Deleted: 2 things. ") and not now.listings["Games"].items and now.thing("folder", "Games").files == 0
    assert (pi.home / "Files" / "Games" / "Saves" / "a.sav").exists(), "it is in the list on its own"
    now = do(pi, ("erase", "", marks(pi, "", "notes.txt")))
    assert now.good and now.thing("rest", "") is None


def test_nobody_deletes_something_else_than_what_they_have_seen(pi):
    old = marks(pi, "Games", "big.nes", "small.nes")
    put(pi.home / "Files" / "Games" / "big.nes", 300_000)       # another film with the same name
    now = do(pi, ("erase", "Games", old))
    assert not now.good and "look again" in now.note and (pi.home / "Files" / "Games" / "big.nes").exists() and not (pi.home / "Files" / "Games" / "small.nes").exists()
    now = do(pi, ("erase", "Games", ["../..", "Many", "", "0" * 12]))
    assert not now.good and (pi.home / "Files" / "Games" / "Many" / "one.nes").exists()


def test_folders_of_apps_and_what_is_outside_cannot_be_deleted(pi, tmp_path):
    put(tmp_path / "precious" / "x")
    for wrong in "..", "../home", "Games/../../..", str(tmp_path / "precious"):
        assert not do(pi, ("erase", wrong, ["0" * 12])).good
    listing = do(pi, ("open", "")).listings[""]
    assert "Games" not in names(listing)
    assert (tmp_path / "precious" / "x").exists() and (pi.home / "Files" / "Games" / "big.nes").exists()


def test_a_link_goes_and_what_it_leads_to_stays(pi, tmp_path, link):
    precious = put(tmp_path / "precious" / "deep" / "film", 5_000_000)
    link(pi.home / "Files" / "Games" / "link", tmp_path / "precious")
    link(pi.home / "Files" / "Games" / "Many" / "inside", tmp_path / "precious")
    listing = do(pi, ("open", "Games")).listings["Games"]
    assert all(item.size < 1_000_000 for item in listing.items), "what a link leads to is not in this folder"
    assert do(pi, ("open", "Games/link")).listings["Games/link"].gone, "and nobody gets there through it"
    do(pi, ("erase", "Games", marks(pi, "Games", "Many")))
    assert precious.exists() and not (pi.home / "Files" / "Games" / "Many" / "one.nes").exists()
    do(pi, ("erase", "Games", marks(pi, "Games", "link")))
    assert precious.exists()


def test_a_folder_of_files_that_is_itself_a_link(pi, tmp_path, link):
    """The films may be on another disk, but nobody deletes through a link that lies in the folder of an app."""
    precious = put(tmp_path / "precious" / "film", 5_000_000)
    link(pi.home / ".cache" / "arcade" / "covers" / "way", tmp_path / "precious")
    look(pi)
    do(pi, ("clear", "arcade"))
    assert precious.exists()


def test_cleaning_up(helper, pi, tmp_path):
    put(clean.DEBS / "kodi.deb", 3_000_000)
    put(tmp_path / "apps" / stores.WORK / "new-1" / "racing" / "x", 1_500_000)
    put(pi.home / ".cache" / "thumbnails" / "x", 1_200_000)
    now = look(pi)
    assert {waste.kind for waste in now.waste} == {"downloads", "leftovers", "caches"} and now.can_go == now.waste and 7_700_000 < now.spare < 7_900_000
    assert next(waste for waste in now.waste if waste.kind == "caches").of == ("Arcade", "the system")
    now = do(pi, ("clean",))
    assert now.good and now.note == "8 MB have been freed. 50.0 GB are free now." and helper == ["clean"] and now.spare < 50_000 and not now.busy
    assert not (tmp_path / "apps" / stores.WORK).exists() and (pi.home / ".config" / "arcade" / "save").exists() and (pi.home / "Files" / "Games" / "big.nes").exists()
    assert do(pi, ("clean",)).note == "Everything was tidy already."


def test_without_the_helper_the_rest_still_works(pi):
    put(clean.DEBS / "kodi.deb", 3_000_000)
    now = look(pi)
    assert not now.helper and [waste.kind for waste in now.can_go] == ["caches"] and "downloads" in {waste.kind for waste in now.waste}
    now = do(pi, ("clean",))
    assert now.good and now.note.startswith("2 MB have been freed") and (clean.DEBS / "kodi.deb").exists()


def test_what_could_not_be_cleaned_up_is_said(pi, helper, monkeypatch):
    monkeypatch.setattr(packages, "clean", lambda _what: False)
    put(clean.DEBS / "kodi.deb", 3_000_000)
    now = do(pi, ("clean",))
    assert not now.good and "This could not be cleaned up: downloaded packages." in now.note


def test_nothing_is_cleaned_up_while_the_store_is_at_it(pi, helper):
    pi.store.busy = ("arcade",)
    put(clean.DEBS / "kodi.deb", 3_000_000)
    assert "just installing" in do(pi, ("clean",)).note and not helper
    pi.clock[0] += storage.FIRST + 1
    pi.step()
    assert not helper, "and not by itself either"


def test_it_tidies_up_a_minute_after_the_start_and_once_a_day(pi, helper, tmp_path):
    put(clean.DEBS / "kodi.deb", 3_000_000)
    pi.step()
    assert not helper
    pi.clock[0] += storage.FIRST + 1
    pi.play("arcade")
    pi.step()
    assert not helper, "an app is on"
    pi.rest()
    pi.step()
    assert helper == ["clean"] and not pi.now.note and not pi.now.line and (pi.home / ".cache" / "arcade" / "covers" / "a.png").exists(), "caches are of use as long as there is room"
    put(clean.DEBS / "again.deb", 3_000_000)
    pi.clock[0] += storage.DAILY / 2
    pi.step()
    assert helper == ["clean"]
    pi.clock[0] += storage.DAILY / 2
    pi.step()
    assert helper == ["clean", "clean"]


def test_it_makes_room_by_itself_when_the_card_is_full(pi, helper, card, monkeypatch):
    cover = pi.home / ".cache" / "arcade" / "covers" / "a.png"
    card[1] = limit(card[0]) - 1_000_000
    put(clean.DEBS / "kodi.deb", 3_000_000)
    empty = packages.clean
    monkeypatch.setattr(packages, "clean", lambda what: (empty(what), card.__setitem__(1, card[1] + 3_000_000))[0])
    pi.clock[0] += storage.CHECK
    pi.play("arcade")
    pi.step()
    assert pi.now.short and not helper and pi.now.line == "Only 5.0 GB free", "nothing happens while an app is on"
    pi.rest()
    pi.step()
    assert helper == ["clean"] and not pi.now.short and pi.now.line == "3 MB cleaned up" and cover.exists(), "the caches could stay"
    pi.seen()
    assert not pi.now.line
    card[1] = GB
    pi.clock[0] += storage.AGAIN + 1
    pi.step(), pi.step()
    assert not cover.exists() and pi.now.short and pi.now.line == "Only 1.0 GB free"
    pi.seen()
    assert pi.now.line, "this one stays until there is room"
    assert (pi.home / "Files" / "Games" / "big.nes").exists() and (pi.home / ".config" / "arcade" / "save").exists()
    put(cover, 2_000_000)
    pi.clock[0] += storage.CHECK
    pi.step()
    assert cover.exists(), "it does not try again and again"
    card[1] = 50 * GB
    pi.clock[0] += storage.CHECK
    pi.step()
    assert not pi.now.line and not pi.now.short


# -- what an app needs hours to make again ---------------------------------------------------------
PICTURES = {"path": ".cache/arcade/moments", "title": "Pictures of games", "loss": "Games show drawn covers until they have been tried again."}


@pytest.fixture()
def night(pi):
    """The same with the pictures of a long night. Returns one of them."""
    file = next(app.folder for app in apps.find() if app.name == "Arcade") / apps.MANIFEST
    facts = json.loads(file.read_text(encoding="utf-8"))
    file.write_text(json.dumps({**facts, "data": [*facts["data"], ".cache/arcade"], "cache": [*facts["cache"], PICTURES]}), encoding="utf-8")
    return put(pi.home / ".cache" / "arcade" / "moments" / "one.jpg", 3_000_000)


def test_what_took_a_night_has_a_line_of_its_own_and_is_no_cache(pi, night):
    now = look(pi)
    arcade, (hoard,) = now.thing("app", "arcade"), now.thing("app", "arcade").costly
    assert (hoard.title, hoard.loss) == (PICTURES["title"], PICTURES["loss"]) and 3_000_000 <= hoard.size < 3_050_000
    assert arcade.cache < 2_100_000 and arcade.data < 100_000 and arcade.size == arcade.code + arcade.data + hoard.size
    assert sum(waste.size for waste in now.waste if waste.kind == "caches") < 2_100_000 and sum(now.parts) == now.total


def test_cleaning_up_and_clearing_the_cache_keep_the_pictures_of_the_night(pi, helper, night):
    cover = pi.home / ".cache" / "arcade" / "covers" / "a.png"
    look(pi)
    now = do(pi, ("clean",))
    assert now.good and not cover.exists() and night.exists() and now.thing("app", "arcade").costly[0].size >= 3_000_000
    put(cover, 2_000_000)
    assert do(pi, ("clear", "arcade")).good and not cover.exists() and night.exists()


def test_the_pictures_of_the_night_go_if_somebody_says_so(pi, night):
    look(pi)
    now = do(pi, ("drop", "arcade", PICTURES["path"]))
    assert now.good and now.note == "Deleted: Pictures of games. 3 MB have been freed." and not now.busy and not night.exists()
    assert (pi.home / ".cache" / "arcade" / "covers" / "a.png").exists() and (pi.home / ".config" / "arcade" / "save").exists()
    assert now.thing("app", "arcade").costly[0].size < 10_000


@pytest.mark.parametrize("number, path", [("arcade", ".cache/arcade/covers"), ("arcade", ".config/arcade"), ("arcade", "../.."), ("arcade", "Files"), ("none", ".cache/arcade/moments")])
def test_nothing_else_goes_that_way(pi, night, number, path):
    now = do(pi, ("drop", number, path))
    assert not now.good and night.exists() and (pi.home / ".cache" / "arcade" / "covers" / "a.png").exists() and (pi.home / ".config" / "arcade" / "save").exists()


def test_the_pictures_of_the_night_stay_while_the_app_is_on(pi, night):
    look(pi)
    pi.play("arcade")
    now = do(pi, ("drop", "arcade", PICTURES["path"]))
    assert not now.good and "is on" in now.note and night.exists()


def test_when_the_card_is_full_they_are_the_last_thing_before_the_files_of_people(pi, helper, card, monkeypatch, night):
    cover = pi.home / ".cache" / "arcade" / "covers" / "a.png"
    empty, needed = clean.empty, [cover]
    card[1] = limit(card[0]) - 1_000_000

    def emptied(path, *rest):
        good = empty(path, *rest)
        if all(not file.exists() for file in needed):
            card[1] = limit(card[0]) + 5_000_000
        return good
    monkeypatch.setattr(clean, "empty", emptied)
    pi.clock[0] += storage.CHECK
    pi.step()
    pi.step()
    assert not cover.exists() and night.exists() and not pi.now.short and pi.now.line == "2 MB cleaned up", "the caches were enough"
    needed.append(night)
    put(cover, 2_000_000)
    card[1] = limit(card[0]) - 1_000_000
    pi.clock[0] += storage.AGAIN + 1
    pi.step(), pi.step()
    assert not cover.exists() and not night.exists() and not pi.now.short and pi.now.line == "5 MB cleaned up, with Pictures of games of Arcade"
    assert (pi.home / "Files" / "Games" / "big.nes").exists() and (pi.home / ".config" / "arcade" / "save").exists()


@pytest.mark.parametrize(("total", "least"), [(8 * GB, 2 * GB), (32 * GB, 2 * GB), (64 * GB, 3.2 * GB), (117 * GB, 5 * GB), (2000 * GB, 5 * GB)])
def test_when_room_is_short(total, least):
    assert limit(total) == least


def test_uploads_that_nobody_goes_on_with(pi, helper):
    old = put(pi.home / "Files" / "Games" / f".pi-home-{'a' * 16}-9000000-film.nes.part", 2_000_000, age=5 * 86400)
    new = put(pi.home / "Files" / "Games" / f".pi-home-{'b' * 16}-9000000-other.nes.part", 2_000_000)
    now = look(pi)
    if not any(waste.kind == "leftovers" for waste in now.waste):
        pytest.fail(f"{old.name} is not found")
    pi.clock[0] += storage.FIRST + 1
    pi.step()
    assert not old.exists() and new.exists()
    assert "other.nes (not complete)" in [item.label for item in do(pi, ("open", "Games")).listings["Games"].items]


def test_counting_ends_at_once_when_an_app_starts(pi):
    pi.look()
    seen = []

    def stop():
        seen.append(1)
        if len(seen) == 3:
            pi.play("arcade")
        if pi._counting and pi.playing:
            raise storage.Stopped
    pi._scales.breath = stop
    pi._wanted = True
    pi.step()
    assert not pi.now.known and not pi.now.looking and len(seen) == 3
    pi.rest()
    assert look(pi).known


def test_the_thread_runs_and_ends(pi):
    pi.clean()
    pi.start()
    until = time.monotonic() + 20
    while (pi.now.busy or not pi.now.known) and time.monotonic() < until:
        time.sleep(0.01)
    assert pi.now.known and pi.now.note
    pi.close()
    pi.join(10)
    assert not pi.is_alive() and threading.active_count() >= 1


def test_no_apps_and_no_files(tmp_path, card):
    pi = Storage(Shop(tmp_path), folder_of_people())
    pi.begin()
    now = look(pi)
    assert [(thing.kind, thing.size) for thing in now.things][1:] == [("folder", 0)] * 3 and now.things[0].kind == "home" and not now.waste and sum(now.parts) == now.total
