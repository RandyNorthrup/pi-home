"""The folder for films, music, pictures and games, and how files get there."""

from io import BytesIO
import os
from pathlib import Path
import sys
import threading
import time
import tracemalloc
from types import SimpleNamespace
import zlib

import pytest

from pi_home import apps, files as module
from pi_home.files import BACK, SPARE, Files, Refused, read_folders, safe

posix = pytest.mark.skipif(sys.platform == "win32", reason="needs a system with real links")
NES = {"path": "Games/NES", "title": "Nintendo (NES)", "types": [".nes", ".zip"], "about": "Games for the NES"}
FILM = bytes(range(256)) * 40_000       # 10 MB
SIZE = len(FILM)


@pytest.fixture()
def files():
    files = Files()
    files.prepare([SimpleNamespace(folders=read_folders([NES]))])
    return files


def free(monkeypatch, size):
    monkeypatch.setattr(module.shutil, "disk_usage", lambda _: SimpleNamespace(free=size))


def begin(files, name="Film.mkv", size=SIZE, folder="Movies", **more):
    return files.begin(folder, name, size, 1, **more)


def piece(files, number, at, data, turn=None, check=None, read=None):
    return files.write(number, at, turn or time.monotonic_ns(), len(data), zlib.crc32(data) if check is None else check, read or BytesIO(data).readinto)


def send(files, name="Film.mkv", data=FILM, folder="Movies", **more):
    start = begin(files, name, len(data), folder, **more)
    return piece(files, start["id"], start["have"], data[start["have"]:]) if "id" in start else start


def names(folder):
    return sorted(path.name for path in folder.iterdir())


# -- the folders ---------------------------------------------------------------------------------
def test_the_folders_are_there_from_the_start_and_stay_when_an_app_goes(files):
    assert files.place == Path.home() / "Files" and names(files.place) == ["Games", "Movies", "Music", "Pictures"]
    (files.place / "Games" / "NES" / "Mine.nes").write_bytes(b"game")
    files.prepare([])
    assert "Games/NES" not in files.folders and (files.place / "Games" / "NES" / "Mine.nes").read_bytes() == b"game"
    (files.place / "Music").rmdir()
    files.prepare([])
    assert (files.place / "Music").is_dir(), "somebody has deleted it on a computer"


def test_somebody_can_choose_another_disk(tmp_path, monkeypatch):
    monkeypatch.setenv("PI_HOME_FILES", str(tmp_path / "disk"))
    files = Files()
    files.prepare([])
    assert (tmp_path / "disk" / "Movies").is_dir()


def test_an_app_names_its_folders_in_its_manifest(install, caplog):
    install("Console", folders=[NES, {"path": "Movies", "title": "Films", "types": [".ISO"]}])
    install("Player", folders=[{"path": "Music", "title": "Music"}])
    install("Bad", folders=[{"path": "../.ssh", "title": "Keys"}])
    found = apps.find()
    assert [app.name for app in found] == ["Console", "Player"]
    every = module.together(found)
    assert every["Games/NES"].types == (".nes", ".zip") and every["Games/NES"].title == "Nintendo (NES)"
    assert every["Movies"].title == "Movies" and every["Movies"].types[0] == ".mp4" and every["Movies"].types[-1] == ".iso", "it takes what both of them want"
    assert every["Music"].takes("anything.xyz"), "one of them wants everything"


def test_an_app_knows_best_what_it_can_play(install):
    install("Cinema", folders=[{"path": "Movies", "title": "Films", "about": "H.264 up to 1080p, H.265 only small"}])
    install("Player", folders=[{"path": "Movies", "title": "Films", "about": "Something else"}, {"path": "Music", "title": "Music"}])
    every = module.together(apps.find())
    assert every["Movies"].about == "H.264 up to 1080p, H.265 only small" and every["Music"].about == "Songs and albums, with their covers"
    assert module.together([])["Movies"].about == "Films and videos, with their subtitles", "once the app has gone"


@pytest.mark.parametrize("path", ["", "/etc", "..", "../x", "Games/..", "Games/../..", ".hidden", "Games/.hidden", "Games//NES", "Games/", "Games\\NES", "C:/x", "~", "a/b/c/d", "con", "Games/NUL", "x\n", "x\0", "x" * 60, " x", "x ", "x.", "-x", "<b>", "é", 5, None, ["Games"]])
def test_no_app_gets_a_folder_somewhere_else(path):
    with pytest.raises(ValueError, match="path"):
        read_folders([{**NES, "path": path}])


@pytest.mark.parametrize("facts", [{"title": ""}, {"title": "x" * 41}, {"title": "a\nb"}, {"title": 5}, {"about": "x" * 81}, {"about": "a\u202eb"}, {"types": "nes"}, {"types": ["nes"]}, {"types": [".n/s"]}, {"types": ["."]}, {"types": [5]}, {"types": [".a"] * 61}])
def test_a_folder_that_makes_no_sense(facts):
    with pytest.raises(ValueError, match="folder"):
        read_folders([{**NES, **facts}])
    for wrong in {}, "Games", [5], [NES] * 61:
        with pytest.raises(ValueError, match="folders"):
            read_folders(wrong)


@posix
def test_the_folder_may_be_a_link_to_another_disk_but_nothing_in_it(files, tmp_path):
    """Whoever may write into the share must not get at the rest of the Raspberry Pi with it."""
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "secret.mp3").write_text("mine")
    music = files.place / "Music"
    (music / "Way out").symlink_to(outside)
    (music / "song.mp3").symlink_to(outside / "secret.mp3")
    seen = files.look("Music")
    assert not seen["folders"] and not seen["files"]
    for work in (lambda: files.open("Music/Way out", "secret.mp3"), lambda: files.open("Music", "song.mp3"), lambda: files.make("Music/Way out", "x"), lambda: files.rename("Music/Way out", "secret.mp3", "x"),
                 lambda: files.look("Music/Way out"), lambda: files.delete("Music/Way out", "secret.mp3"), lambda: begin(files, "a.mp3", folder="Music/Way out"), lambda: begin(files, "Way out/a.mp3", folder="Music")):
        with pytest.raises(Refused):
            work()
    assert send(files, "song.mp3", b"new", "Music", how="replace")["name"] == "song.mp3"
    files.delete("Music", "Way out")
    assert (outside / "secret.mp3").read_text() == "mine" and names(outside) == ["secret.mp3"] and names(music) == ["song.mp3"], "only the links are gone"
    hidden = music / module._hidden("b.mp3", 5, 1)
    hidden.symlink_to(outside / "secret.mp3")
    with pytest.raises(Refused):
        begin(files, "b.mp3", 5, "Music")
    assert (outside / "secret.mp3").read_text() == "mine"
    (tmp_path / "disk").mkdir()
    (tmp_path / "linked").symlink_to(tmp_path / "disk")
    other = Files(tmp_path / "linked")
    other.prepare([])
    assert send(other)["done"] and (tmp_path / "disk" / "Movies" / "Film.mkv").read_bytes() == FILM


# -- names ----------------------------------------------------------------------------------------
@pytest.mark.parametrize(("name", "good"), [
    ("Film.mkv", "Film.mkv"), ("  two   spaces .mp3", "two spaces.mp3"), ("Kafe\u0301.mp3", "Kaf\u00e9.mp3"), ("雨の歌.mp3", "雨の歌.mp3"),
    ("<img src=x onerror=alert(1)>.mp3", "_img src=x onerror=alert(1)_.mp3"), ('a"b:c|d?.mp3', "a_b_c_d_.mp3"), ("a\r\nb.mp3", "a b.mp3"), ("a\x1b[31mb\0.mp3", "a[31mb.mp3"), ("gpj.\u202e3pm", "gpj.3pm"),
    ("..", "file"), (".bashrc", "bashrc"), ("...", "file"), ("", "file"), ("NUL.mp3", "_NUL.mp3"), ("a.mp3.", "a.mp3"), ("a.mp3 . .", "a.mp3"),
])
def test_names_are_good_for_every_computer(name, good):
    assert safe(name) == good


def test_a_long_name_keeps_its_end():
    for letter in "a", "é", "雨", "🎵":
        name = safe(letter * 400 + ".mp3")
        assert name.endswith(f"{letter}.mp3") and 150 < len(name.encode()) <= 180 and len(module._hidden(name, module.LARGEST, 1).encode()) < 255


@pytest.mark.parametrize("folder", ["", ".", "..", "/", "/etc", "Movies/..", "Movies/../..", "../Files/Movies", "Movies/", "Movies//", "movies/../Movies", "Movies/.", "Movies/.hidden", "Games", "Nothing", "Movies/missing", "Movies\\..", "Movies/\0", "C:", "C:/Windows", "Movies/" * 20, None, 5, ["Movies"], {}])
def test_no_way_out_of_the_folder(files, folder):
    (files.place / "Movies" / "a.mkv").write_bytes(b"a")
    for work in (files.look, lambda folder: files.delete(folder, "a.mkv"), lambda folder: begin(files, folder=folder), lambda folder: files.check(folder, ["a.mkv"]),
                 lambda folder: files.open(folder, "a.mkv"), lambda folder: files.make(folder, "x"), lambda folder: files.rename(folder, "a.mkv", "b")):
        with pytest.raises(Refused):
            work(folder)
    assert (files.place / "Movies" / "a.mkv").exists()


def test_a_name_leads_nowhere_else_either(files):
    for name in "../../../evil.mkv", "/etc/evil.mkv", "..\\..\\evil.mkv", "C:\\evil.mkv", "\\\\pc\\evil.mkv", "./.././evil.mkv":
        assert send(files, name, b"x", how="both")["done"]
    found = [path for path in files.place.parent.rglob("*") if path.is_file()]
    assert len(found) == 4 and all((files.place / "Movies") in path.parents for path in found), "three of them are the same file"
    for name in "../Movies", "..", ".", "", "a/b", "../../x", ".bashrc", "x\0", None, 5, "a\\..\\b" if os.name == "nt" else "a/..":
        with pytest.raises(Refused):
            files.delete("Movies", name)
    with pytest.raises(Refused):
        begin(files, "a/b/c/d/e.mkv")
    for name in "", None, 5, "x" * 3_000, "/", "..":
        with pytest.raises(Refused):
            begin(files, name)


# -- a file comes -----------------------------------------------------------------------------------
def test_a_file_has_its_name_only_when_all_of_it_is_there(files):
    start, movies = begin(files), files.place / "Movies"
    assert start["have"] == 0 and piece(files, start["id"], 0, FILM[:6_000_000]) == {"have": 6_000_000}
    assert all(name.startswith(".pi-home-") for name in names(movies)) and files.coming()[0] == "Film.mkv" and 0.5 < files.coming()[1] < 0.7
    seen = files.look("Movies")
    assert not seen["files"] and seen["waiting"][0] == {"name": "Film.mkv", "id": names(movies)[0], "size": len(FILM), "have": 6_000_000, "now": True}
    assert piece(files, start["id"], 6_000_000, FILM[6_000_000:]) == {"have": len(FILM), "done": True, "name": "Film.mkv"}
    assert names(movies) == ["Film.mkv"] and (movies / "Film.mkv").read_bytes() == FILM and files.coming() is None
    assert begin(files) == {"done": True, "name": "Film.mkv"}, "only the last answer was lost"
    assert send(files, "Empty.srt", b"") == {"done": True, "name": "Empty.srt"}


def test_a_lost_connection_costs_one_piece_at_most(files):
    start = begin(files)
    piece(files, start["id"], 0, FILM[:5_000_000])
    broken = BytesIO(FILM[5_000_000:7_000_000])
    for read in broken.readinto, lambda _: (_ for _ in ()).throw(ConnectionResetError()), lambda _: (_ for _ in ()).throw(TimeoutError()):
        with pytest.raises(Refused, match="connection"):
            piece(files, start["id"], 5_000_000, FILM[5_000_000:], read=read)
    again = begin(files)
    assert again["have"] == 5_000_000 and again["id"] != start["id"]
    with pytest.raises(Refused, match="not known"):
        piece(files, start["id"], 5_000_000, FILM[5_000_000:])
    assert piece(files, again["id"], 5_000_000, FILM[5_000_000:])["done"] and (files.place / "Movies" / "Film.mkv").read_bytes() == FILM


def test_it_goes_on_after_a_restart_a_little_earlier(files):
    """A disk may not have written the last bytes before a power cut."""
    piece(files, begin(files)["id"], 0, FILM[:9_000_000])
    after = Files()
    after.prepare([])
    start = begin(after)
    assert start["have"] == 9_000_000 - BACK and piece(after, start["id"], start["have"], FILM[start["have"]:])["done"]
    assert (after.place / "Movies" / "Film.mkv").read_bytes() == FILM


def test_a_damaged_piece_does_not_count(files):
    start = begin(files)
    with pytest.raises(Refused, match="damaged"):
        piece(files, start["id"], 0, FILM[:3_000_000], check=zlib.crc32(FILM[:2_999_999]))
    assert (files.place / "Movies" / module._hidden("Film.mkv", len(FILM), 1)).stat().st_size == 0
    assert piece(files, start["id"], 0, FILM)["done"]


def test_only_the_next_piece_is_taken_and_only_once(files):
    start = begin(files)
    piece(files, start["id"], 0, FILM[:1000], turn=5)
    for at, turn, data in (0, 6, b"x"), (1000, 5, b"x"), (1000, 4, b"x"), (999, 6, b"x"), (-1, 6, b"x"), (1000, 6, b""), (1000, 6, FILM), ("1000", 6, b"x"), (1000.0, 6, b"x"), (None, 6, b"x"), (1000, None, b"x"), (True, 6, b"x"):
        with pytest.raises(Refused, match="does not fit"):
            files.write(start["id"], at, turn, len(data), zlib.crc32(data), BytesIO(data).readinto)
    for number in "nothing", None, 5, [], {}:
        with pytest.raises(Refused, match="not known"):
            files.write(number, 1000, 6, 1, 0, BytesIO(b"x").readinto)


@pytest.mark.parametrize("facts", [{"size": -1}, {"size": "5"}, {"size": 5.0}, {"size": True}, {"size": None}, {"size": 2 ** 50}, {"how": "delete"}, {"how": ["replace"]}])
def test_nonsense_is_refused(files, facts):
    with pytest.raises(Refused, match="not possible"):
        begin(files, **facts)


def test_nothing_is_overwritten_unless_somebody_says_so(files):
    movies = files.place / "Movies"
    (movies / "Film.mkv").write_bytes(b"old")
    assert begin(files) == {"there": True, "name": "Film.mkv"} and names(movies) == ["Film.mkv"]
    assert send(files, how="both")["name"] == "Film (2).mkv" and (movies / "Film.mkv").read_bytes() == b"old"
    assert send(files, data=b"third", how="both")["name"] == "Film (3).mkv"
    assert send(files, data=b"new", how="replace")["name"] == "Film.mkv" and (movies / "Film.mkv").read_bytes() == b"new"
    (movies / "Series.mkv").mkdir()
    assert begin(files, "Series.mkv", how="replace")["there"], "a folder is never replaced"
    start = begin(files, "Late.mkv", 3)
    (movies / "Late.mkv").write_bytes(b"from a computer")
    assert piece(files, start["id"], 0, b"abc")["name"] == "Late (2).mkv" and (movies / "Late.mkv").read_bytes() == b"from a computer", "it came through the share meanwhile"


def test_a_disk_without_links_works_as_well(files, monkeypatch):
    def none(*_):
        raise PermissionError(1, "Operation not permitted")

    monkeypatch.setattr(module.os, "link", none)
    assert send(files)["name"] == "Film.mkv" and send(files, data=b"b", how="both")["name"] == "Film (2).mkv" and names(files.place / "Movies") == ["Film (2).mkv", "Film.mkv"]


def test_a_wrong_kind_is_refused_with_a_reason(files):
    with pytest.raises(Refused, match=r"notes.pdf does not belong here. Movies takes .mp4 .mkv"):
        begin(files, "notes.pdf")
    with pytest.raises(Refused, match="does not belong"):
        begin(files, "page.html", folder="Games/NES")
    found = files.check("Games/NES", ["A.NES", "b.html", "Disk/<c>.zip"])
    assert [(one["name"], one["fits"], one["there"]) for one in found] == [("A.NES", True, False), ("b.html", False, False), ("Disk/_c_.zip", True, False)]


def test_a_folder_comes_with_what_is_in_it(files):
    assert send(files, "Album/01.mp3", b"one", "Music")["done"] and send(files, "Album/CD 2/01.mp3", b"two", "Music")["done"]
    assert files.look("Music")["folders"] == ["Album"] and files.look("Music/Album") == {"folders": ["CD 2"], "files": [{"name": "01.mp3", "size": 3}], "more": 0, "waiting": []}
    files.delete("Music", "Album")
    assert not names(files.place / "Music")


# -- space -------------------------------------------------------------------------------------------
def test_what_does_not_fit_is_refused_before_it_starts(files, monkeypatch):
    free(monkeypatch, SPARE + 5_000_000)
    with pytest.raises(Refused, match="not enough space. 5 MB are free for files, because 1 GB always stays free"):
        begin(files)
    assert not names(files.place / "Movies") and files.room() == 5_000_000
    free(monkeypatch, SPARE - 5)
    assert files.room() == 0
    with pytest.raises(Refused, match="not enough space"):
        begin(files, size=1)


def test_two_people_cannot_get_the_same_space(files, monkeypatch):
    free(monkeypatch, SPARE + 15_000_000)
    first = begin(files, "First.mkv", 10_000_000)
    assert files.room() == 5_000_000
    with pytest.raises(Refused, match="not enough space"):
        begin(files, "Second.mkv", 10_000_000)
    files.rest(first["id"])
    assert files.room() == 15_000_000 and begin(files, "Second.mkv", 10_000_000)["have"] == 0, "whoever stops makes room at once"


def test_one_gigabyte_stays_free_whatever_happens_meanwhile(files, monkeypatch):
    start = begin(files)
    piece(files, start["id"], 0, FILM[:1_000_000])
    free(monkeypatch, SPARE + 999_999)      # an update has come, or a computer has filled the disk
    with pytest.raises(Refused, match="not enough space"):
        piece(files, start["id"], 1_000_000, FILM[1_000_000:2_000_000])
    assert files.look("Movies")["waiting"][0]["have"] == 1_000_000, "it goes on once there is space again"


def test_a_full_disk_is_told(files, monkeypatch):
    start = begin(files)

    def full(*_):
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(module, "_write_all", full)
    with pytest.raises(Refused, match="SD card of the Raspberry Pi is full"):
        piece(files, start["id"], 0, FILM)


def test_memory_does_not_grow_with_the_file(files):
    size = 48 * 1024 * 1024
    start = begin(files, "Large.mkv", size)

    def zeros(room):
        room[:] = bytes(len(room))
        return len(room)

    tracemalloc.start()
    try:
        with pytest.raises(Refused, match="damaged"):
            files.write(start["id"], 0, 1, size, 1, zeros)
        assert tracemalloc.get_traced_memory()[1] < 2_000_000
    finally:
        tracemalloc.stop()


# -- what is left over, and deleting --------------------------------------------------------------------
def test_what_nobody_finishes_goes_after_three_days(files):
    for name in "Old.mkv", "New.mkv":
        piece(files, begin(files, name)["id"], 0, FILM[:1000])
    old = files.place / "Movies" / module._hidden("Old.mkv", len(FILM), 1)
    os.utime(old, (1, 1))
    files.tidy()
    assert old.exists(), "somebody may be sending it right now"
    after = Files()
    after.prepare([])
    (files.place / "Movies" / ".pi-home-mine").write_text("not from here")
    after.tidy()
    assert names(files.place / "Movies") == [module._hidden("New.mkv", len(FILM), 1), ".pi-home-mine"]
    os.utime(files.place / "Movies" / module._hidden("New.mkv", len(FILM), 1), (1, 1))
    after.tidy()
    assert len(names(files.place / "Movies")) == 2, "it looks once a day"
    assert not after.look("Movies")["waiting"] and names(files.place / "Movies") == [".pi-home-mine"], "but a folder that somebody opens is right at once"


def test_deleting_ends_what_is_on_its_way(files):
    start, going, read = begin(files), threading.Event(), threading.Event()
    said = []

    def slow(room):
        going.set()
        read.wait(5)
        return 0

    def work():
        try:
            files.write(start["id"], 0, 1, 1000, 0, slow, read.set)
        except Refused as error:
            said.append(str(error))

    thread = threading.Thread(target=work)
    thread.start()
    assert going.wait(5)
    files.delete("Movies", files.look("Movies")["waiting"][0]["id"])
    thread.join(5)
    assert said == ["The connection was lost."] and not names(files.place / "Movies")
    with pytest.raises(Refused, match="not known"):
        piece(files, start["id"], 0, FILM)


def test_two_phones_cannot_mix_the_same_file(files):
    start = begin(files, who="one")
    piece(files, start["id"], 0, FILM[:1000])
    with pytest.raises(Refused, match="Somebody else is sending this file right now"):
        begin(files, who="two")
    files.rest(start["id"])
    assert begin(files, who="two")["have"] == 1000


def test_a_folder_of_an_app_cannot_be_deleted(files):
    files.prepare([SimpleNamespace(folders=read_folders([{"path": "Music/Karaoke", "title": "Karaoke"}]))])
    (files.place / "Music" / "Album").mkdir()
    with pytest.raises(Refused, match="belongs to an app"):
        files.delete("Music", "Karaoke")
    files.delete("Music", "Album")
    files.delete("Music", "Album")      # somebody else was faster
    assert names(files.place / "Music") == ["Karaoke"]


def test_a_very_full_folder_is_shown_in_part(files, monkeypatch):
    monkeypatch.setattr(module, "MOST", 3)
    for number in range(5):
        (files.place / "Music" / f"{number}.mp3").write_bytes(b"x" * number)
    seen = files.look("Music")
    assert [one["name"] for one in seen["files"]] == ["0.mp3", "1.mp3", "2.mp3"] and seen["more"] == 2 and files.count(files.folders["Music"]) == 5
    monkeypatch.setattr(module.os, "scandir", None)
    assert files.count(files.folders["Music"]) == 5, "it does not count again if nothing has changed"


# -- new folders and new names -------------------------------------------------------------------------
def test_a_new_folder(files):
    assert files.make("Movies", "  Films: for\tkids ") == "Films_ for kids" and files.make("Movies/Films_ for kids", "Old ones") == "Old ones"
    assert (files.place / "Movies/Films_ for kids/Old ones").is_dir()
    for name in "Films_ for kids", "", " . ", None, 5, "x" * 3000:
        with pytest.raises(Refused):
            files.make("Movies", name)
    with pytest.raises(Refused, match="no such folder"):
        files.make("", "Everything")
    path = "Movies"
    with pytest.raises(Refused, match="too deep"):
        while True:
            path += "/" + files.make(path, "x")
    assert path.count("x") >= 5


def test_a_new_name_keeps_the_ending(files):
    place = files.place / "Movies"
    (place / "a.b.mkv").write_bytes(b"film")
    assert files.rename("Movies", "a.b.mkv", "Mr. Nobody") == "Mr. Nobody.mkv"
    assert files.rename("Movies", "Mr. Nobody.mkv", "Film.MKV") == "Film.MKV" and files.rename("Movies", "Film.MKV", "Film") == "Film.MKV"
    assert files.rename("Movies", "Film.MKV", "film") == "film.MKV", "only another size of a letter"
    assert names(place) == ["film.MKV"] and (place / "film.MKV").read_bytes() == b"film"
    (place / "Other.MKV").write_bytes(b"other")
    with pytest.raises(Refused, match="is there already"):
        files.rename("Movies", "film.MKV", "Other")
    assert (place / "Other.MKV").read_bytes() == b"other"
    for name, new in ("nothing.mkv", "x"), ("../Music", "x"), (".hidden", "x"), ("film.MKV", ""), ("film.MKV", None), (None, "x"):
        with pytest.raises(Refused):
            files.rename("Movies", name, new)
    assert files.rename("Movies", "film.MKV", "../../x") == "_._x.MKV" and names(place) == ["Other.MKV", "_._x.MKV"]


@pytest.mark.parametrize("wish", ["../x", "../../x", "/etc/x", "..\\x", "C:\\x", "a/../../x", "..x", ".ssh", ".pi-home-0123456789abcdef-5-x.part", "NUL", "con.txt", "x\0y", "x\ny", "\u202ex", "x."])
def test_a_new_name_leads_nowhere_else(files, wish):
    """Neither out of its folder, nor to a hidden one, nor to one that a computer in the network cannot have."""
    place, before = files.place / "Movies", sorted(files.place.iterdir())
    (place / "a.mkv").write_bytes(b"film")
    (place / "Old").mkdir()
    made = [files.make("Movies", wish), files.rename("Movies", "a.mkv", f"{wish} b"), files.rename("Movies", "Old", f"{wish} c")]
    assert sorted(made) == names(place) and (place / made[1]).read_bytes() == b"film" and sorted(files.place.iterdir()) == before
    assert not any(name.startswith(".") or module.RESERVED.fullmatch(name) or set(name) & set(module.FORBIDDEN) or not name.isprintable() for name in made)


def test_a_folder_gets_a_new_name_unless_it_belongs_to_an_app(files):
    (files.place / "Music/Mr. Album").mkdir()
    (files.place / "Music/Mr. Album/a.mp3").write_bytes(b"x")
    assert files.rename("Music", "Mr. Album", "Album 2") == "Album 2" and names(files.place / "Music/Album 2") == ["a.mp3"]
    start = begin(files, "b.mp3", 4, "Music/Album 2")
    with pytest.raises(Refused, match="still arriving"):
        files.rename("Music", "Album 2", "Album 3")
    piece(files, start["id"], 0, b"song")
    assert files.rename("Music", "Album 2", "Album 3") == "Album 3"
    files.prepare([SimpleNamespace(folders=read_folders([{**NES, "path": "Music/Karaoke"}]))])
    with pytest.raises(Refused, match="belongs to an app"):
        files.rename("Music", "Karaoke", "x")
