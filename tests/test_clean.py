"""What may be deleted, and above all what may not."""

import os
from pathlib import Path
import sys
import time

import pytest

from pi_home import apps, clean, store

links = pytest.mark.skipif(sys.platform == "win32", reason="needs links")


def put(path, size=1000, age=0.0):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"x" * size)
    if age:
        os.utime(path, (time.time() - age,) * 2)
    return path


@pytest.fixture()
def home():
    return Path.home().resolve()


def of(name, files=None):
    """The caches of an app that may be emptied."""
    everything = apps.find()
    app = next(app for app in everything if app.name == name)
    return clean.caches(app, everything, files or Path.home() / "Files")


@pytest.mark.parametrize("wrong", [
    ".", "..", "/", "", "~", "/etc", "../x", ".cache", ".cache/", ".local", ".local/share", ".config", ".cache/..", ".cache/arcade/..", ".cache/arcade/../../x", ".cache/arcade/./x", ".cache/arcade//x",
    ".cache/other", ".cache/pi_home/store", ".cache/pi_home/arcade", "Files", ".ssh", ".bashrc", "\0", ".cache/arcade\0", 5, None, [".cache/arcade"], {"a": 1},
])
def test_a_manifest_cannot_name_what_is_no_cache_of_its_own(install, home, wrong):
    put(home / ".cache" / "arcade" / "x")
    install("Arcade", cache=[wrong])
    install("Whole", cache=wrong)
    assert [app.cache for app in apps.find()] == [(), ()], "but the apps are there"


@pytest.mark.parametrize("wrong", [
    {"path": ".cache/arcade/moments"}, {"path": ".cache/arcade/moments", "title": "Pictures"}, {"path": ".cache/arcade/moments", "title": 5, "loss": "x"}, {"title": "Pictures", "loss": "x"},
    {"path": "Files", "title": "Pictures", "loss": "x"}, {"path": ".cache/other", "title": "Pictures", "loss": "x"}, {"path": "../x", "title": "Pictures", "loss": "x"}, {"path": [".cache/arcade"], "title": "Pictures", "loss": "x"},
])
def test_what_takes_hours_to_make_again_needs_a_name_and_what_is_lost(install, home, wrong):
    install("Arcade", cache=[wrong, ".cache/arcade/covers"])
    app, = apps.find()
    assert app.costly == () and app.cache == (".cache/arcade/covers",)


def test_no_cache_takes_along_what_takes_hours_to_make_again(install, home):
    entry = {"path": ".cache/arcade/moments", "title": "Pictures of games", "loss": "Games show drawn covers."}
    install("Arcade", data=[".cache/arcade"], cache=[".cache/arcade", ".cache/arcade/moments/a", ".cache/arcade/moments", ".cache/arcade/covers", entry, {**entry, "path": ".cache/arcade/moments/a"}])
    install("Other Arcade", cache=[{**entry, "path": ".cache/arcade-other/x"}])
    put(home / ".cache" / "arcade" / "moments" / "x"), put(home / ".cache" / "arcade" / "covers" / "x")
    app, _ = everything = apps.find()
    assert app.cache == (".cache/arcade/covers",) and [one.path for one in app.costly] == [".cache/arcade/moments"]
    assert clean.costly(app, everything, home / "Files") == [(app.costly[0], home / ".cache" / "arcade" / "moments")]


def test_what_an_app_remembers_is_no_cache(install, home):
    install("Arcade", data=[".local/share/arcade", ".cache/arcade", ".cache/arcade-b/saves"], cache=[".local/share/arcade", ".cache/arcade", ".cache/arcade-b", ".local/share/arcade/covers"])
    assert apps.find()[0].cache == (".cache/arcade", ".local/share/arcade/covers"), "only a part of it can be one, or something below .cache"


def test_nothing_is_a_cache_only_because_of_its_place(install, home):
    install("Arcade", data=[".cache/arcade"])
    put(home / ".cache" / "arcade" / "cores" / "x.so")
    assert not of("Arcade"), "Arcade keeps its cores there"


def test_names_of_everybody_belong_to_nobody(install):
    for name, path in ("Config", ".config"), ("Cache", ".cache"), ("Local", ".local"), ("Share", ".local/share"):
        folder = install(name, cache=[path])
        assert apps.find()[0].cache == ()
        store._clear(folder)
        folder = install(name, data=[path])
        assert not apps.find()
        store._clear(folder)


def test_a_cache_of_another_app_stays(install, home):
    install("Arcade", cache=[".cache/arcade-plus", ".cache/arcade-plus/covers", ".cache/arcade"])
    install("Arcade Plus", data=[".cache/arcade-plus"])
    for name in ".cache/arcade-plus/covers/x", ".cache/arcade/x":
        put(home / name)
    assert of("Arcade") == [home / ".cache" / "arcade"]


def test_a_cache_around_the_files_of_people_or_an_app_stays(install, home, monkeypatch):
    install("Arcade", cache=[".arcade"])
    put(home / ".arcade" / "Files" / "film")
    assert of("Arcade") == [home / ".arcade"] and not of("Arcade", home / ".arcade" / "Files")
    monkeypatch.setenv("PI_HOME_APPS", os.pathsep.join((os.environ["PI_HOME_APPS"], str(home / ".arcade" / "*"))))
    put(home / ".arcade" / "game" / "pi-home.json").write_text('{"name": "Game", "command": ["x"]}')
    assert not of("Arcade"), "there is an app in it"


@pytest.mark.parametrize("name", ["", ".", "..", "/", "a/..", "../a", "a/../b", "a//b", "a/", "/a", "a\0", "a/./b", "none", "a/none", "file/x"])
def test_only_what_is_really_in_the_folder_is_reached(tmp_path, name):
    put(tmp_path / "in" / "a" / "x")
    put(tmp_path / "in" / "b" / "x")
    put(tmp_path / "in" / "file")
    assert clean.reach(tmp_path / "in", name) is None
    assert clean.reach(tmp_path / "in", "a/x") == tmp_path / "in" / "a" / "x"


def test_a_link_on_the_way_ends_it(install, home, tmp_path, link):
    precious = put(tmp_path / "precious" / "cache" / "film")
    install("Arcade", cache=[".cache/arcade", ".arcade/cache", ".arcade-link"])
    link(home / ".cache", tmp_path / "precious")
    link(home / ".arcade", tmp_path / "precious")
    link(home / ".arcade-link", precious.parent)
    (tmp_path / "precious" / "arcade").mkdir()
    assert not of("Arcade") and precious.exists()


def test_what_a_link_in_a_cache_leads_to_stays(home, tmp_path, link):
    precious = put(tmp_path / "precious" / "film")
    put(home / ".cache" / "arcade" / "deep" / "x")
    for name in "folder", "deep/folder":
        link(home / ".cache" / "arcade" / name, tmp_path / "precious")
    gone = clean.empty(home / ".cache" / "arcade", store._clear)
    assert precious.exists() and (home / ".cache" / "arcade").is_dir() and (gone or os.name == "nt")


@links
def test_the_link_itself_goes(home, tmp_path):
    precious = put(tmp_path / "film")
    put(home / ".cache" / "arcade" / "x")
    (home / ".cache" / "arcade" / "file").symlink_to(precious)
    assert clean.empty(home / ".cache" / "arcade", store._clear) and precious.exists() and not os.listdir(home / ".cache" / "arcade")


def test_a_cache_can_be_a_file_and_somebody_can_stop_it(home):
    file, folder = put(home / ".cache" / "arcade" / "library.json"), home / ".cache" / "arcade"
    assert not clean.empty(folder, store._clear, lambda: True) and file.exists()
    assert clean.empty(file, store._clear) and not file.exists() and folder.exists()


def test_downloads_and_old_logs(monkeypatch, tmp_path):
    monkeypatch.setattr(clean, "weight", lambda facts: facts.st_size)
    assert clean.downloads() == 0 == clean.old_logs(), "there are none"
    for name in "a.deb", "partial/b.deb", "lock":
        put(clean.DEBS / name)
    assert clean.downloads() == 2000
    monkeypatch.setattr(clean, "JOURNAL", 2500)
    journal = clean.LOGS / "journal" / "abc"
    for age, name in (1, "system.journal"), (2, "user-1000.journal"), (30, "system@1.journal"), (40, "system@2.journal"):
        put(journal / name, age=age)
    assert clean.old_logs() == 2000, "the newest ones stay, and those that are still written to"
    put(clean.LOGS / "dpkg.log.1", age=clean.OLD + 9)
    put(clean.LOGS / "apt" / "history.log.2.gz", age=clean.OLD + 9)
    put(clean.LOGS / "dpkg.log", age=clean.OLD + 9)
    put(clean.LOGS / "apt" / "term.log.1.xz")
    assert clean.old_logs() == 4000
