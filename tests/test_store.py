"""The Pi Store, with a list and with apps that exist only on this computer."""

import json
import os
from pathlib import Path
import subprocess
import sys

import pytest

from pi_home import apps, store
from pi_home.store import Store, Trouble

LIST = "https://example.org/store/catalog.json"
load = store.load       # the real one
posix = pytest.mark.skipif(sys.platform == "win32", reason="needs sudo and packages")


def git(folder, *words, date=1000):
    who = {f"GIT_{role}_{what}": value for role in ("AUTHOR", "COMMITTER") for what, value in (("NAME", "x"), ("EMAIL", "x@example.org"), ("DATE", f"@{date} +0000"))}
    return subprocess.run(["git", "-c", "core.autocrlf=false", *words], cwd=folder, env={**os.environ, **who}, check=True, capture_output=True, text=True).stdout.strip()


class Shop:
    """The internet: places with code, and the list."""

    def __init__(self, folder):
        self.folder, self.apps, self.pictures, self.asked, self.away, self.busy = folder, {}, {}, [], False, False

    def publish(self, number, version, date=1000, *, code="", broken=False, **facts):
        """A new version of an app."""
        place = self.folder / number
        if not place.exists():
            place.mkdir(parents=True)
            git(place, "init", "-q", "-b", "main")
            git(place, "config", "uploadpack.allowAnySHA1InWant", "true")
        manifest = {"name": number.title(), "command": [sys.executable, "-c", code], **facts}
        (place / "pi-home.json").write_text("{" if broken else json.dumps(manifest))
        (place / "version").write_text(version)
        (place / "pi_home").mkdir(exist_ok=True)
        (place / "pi_home" / "__main__.py").write_text("")
        git(place, "add", ".")
        git(place, "commit", "-q", "-m", version, date=date)
        self.apps[number] = {
            "id": number, "name": manifest["name"], "code": place.as_uri(), "version": version, "commit": git(place, "rev-parse", "HEAD"), "date": date,
            "about": "Something", "cover": f"covers/{number}.jpg", "size": 1000,
        }
        return place

    def load(self, address, most):
        self.asked.append(address)
        if self.away:
            raise Trouble(store.OFFLINE)
        if address == LIST:
            return json.dumps({"format": 1, "apps": list(self.apps.values())}).encode()
        if self.busy:
            raise Trouble("HTTP Error 503: Backend.max_conn reached")
        return b"picture"


@pytest.fixture()
def shop(tmp_path, monkeypatch):
    shop = Shop(tmp_path / "internet")
    monkeypatch.setattr(store, "load", shop.load)
    monkeypatch.setattr(store, "CODE", store.re.compile(r"file://.+"))
    monkeypatch.setattr(store, "WAYS", "file")
    return shop


@pytest.fixture()
def pi(tmp_path, shop):
    """The store of a Raspberry Pi. Pi Home itself is a copy that somebody works on."""
    home = tmp_path / "pi-home"
    home.mkdir()
    pi = Store(tmp_path / "apps", home=home, address=LIST)
    pi.begin()
    pi.step()
    return pi


def do(pi, *orders):
    """Order something and wait until it is done."""
    for act, *words in orders:
        getattr(pi, act)(*words)
    while pi._orders:
        pi.step()
    return pi.now


def look(pi):
    pi.look(now=True)
    pi.step()
    return pi.now


def test_the_list(shop):
    good = {"id": "a-b", "name": " A \n B ", "code": "file:///x", "version": "1.2.0", "commit": "a" * 40, "date": 5}
    text = json.dumps({"format": 1, "apps": [good, {**good, "id": "a-b"}, {**good, "id": "../x"}, {**good, "id": "b", "commit": "main"}, {**good, "id": "c", "code": "ext::sh"}, 7]})
    (offer,) = store.read_list(text, "https://example.org")
    assert offer.name == "A B" and offer.cover == "" and offer.size == 0
    assert store.read_offer({**good, "cover": "covers/a.jpg"}, "https://x").cover == "https://x/covers/a.jpg"
    assert store.read_offer({**good, "cover": "../../a.jpg"}, "https://x").cover == ""
    for wrong in "{", "[]", '{"format": 1}', '{"format": 1, "apps": 5}':
        with pytest.raises(Trouble, match="cannot be read"):
            store.read_list(wrong)
    with pytest.raises(Trouble, match="newer Pi Home"):
        store.read_list('{"format": 2, "apps": []}')


def test_only_places_that_can_be_trusted():
    for address in "http://example.org/x", "file:///etc/passwd":
        with pytest.raises(Trouble):
            load(address, 10)
    assert store.CODE.fullmatch("https://github.com/RandyNorthrup/pi-home")
    for address in "http://github.com/a/b", "https://github.com/a/b/../c", "https://github.com.evil.org/a/b", "https://github.com/a/--upload-pack=x", "ext::sh -c x":
        assert not store.CODE.fullmatch(address)


def test_whose_fault_it_is(monkeypatch, tmp_path):
    def answer(_request, timeout):
        raise answer.error
    monkeypatch.setattr(store.urllib.request, "urlopen", answer)
    for answer.error, words in ((store.urllib.error.HTTPError("x", 503, "Backend.max_conn reached", None, None), store.BUSY), (store.urllib.error.URLError("no route"), store.OFFLINE), (TimeoutError(), store.OFFLINE)):
        with pytest.raises(Trouble) as trouble:
            load("https://example.org/x", 10)
        assert str(trouble.value) == words
    for said, words in ("fatal: unable to access 'x': The requested URL returned error: 503", "try it again later"), ("fatal: unable to access 'x': Could not resolve host: github.com", "connection to the internet"):
        fake = tmp_path / "git.py"
        fake.write_text(f"import sys; print({said!r}, file=sys.stderr); sys.exit(128)")
        run = subprocess.Popen
        with monkeypatch.context() as patch:
            patch.setattr(store.subprocess, "Popen", lambda _command, run=run, fake=fake, **options: run([sys.executable, str(fake)], **options))
            with pytest.raises(Trouble, match=words):
                store.git(tmp_path, "fetch")


def test_an_app_comes_changes_and_goes(shop, pi, tmp_path):
    shop.publish("racing", "1.0.0", data=[".racing.json"])
    assert [offer.name for offer in look(pi).offers] == ["Racing"] and not pi.now.updates and "racing" not in pi.now.mine
    now = do(pi, ("get", "racing"))
    folder = tmp_path / "apps" / "racing"
    assert (folder / "version").read_text() == "1.0.0" and now.note == "Racing is installed." and now.good and not now.waiting
    assert [app.id for app in apps.find()] == ["racing"] and now.mine["racing"].version == "1.0.0" and now.mine["racing"].kind == "store"
    assert sorted(os.listdir(tmp_path / "apps")) == ["racing"], "nothing else is left"

    shop.publish("racing", "1.1.0", 2000)
    assert look(pi).updates == ("racing",)
    now = do(pi, ("get", "racing"))
    assert (folder / "version").read_text() == "1.1.0" and now.note == "Racing is now version 1.1.0." and not now.updates and now.changes == 2

    remembers = Path.home() / ".racing.json"
    remembers.write_text("{}")
    now = do(pi, ("remove", "racing"))
    assert not apps.find() and now.note == "Racing is uninstalled." and remembers.exists() and not os.listdir(tmp_path / "apps")


def test_what_an_app_remembers_goes_only_if_somebody_wants_that(shop, pi):
    shop.publish("studio", "1.0.0", data=[".studio.json", ".local/share/studio"])
    look(pi)
    do(pi, ("get", "studio"))
    home = Path.home()
    (home / ".local" / "share" / "studio" / "deep").mkdir(parents=True)
    (home / ".local" / "share" / "other").mkdir()
    (home / ".local" / "share" / "studio" / "deep" / "visuals").write_bytes(b"x" * 1000)
    (home / ".studio.json").write_text("{}")
    assert store.size_of(store.kept(pi.now.mine["studio"].data)) >= 1002
    pi.remove("studio", data=True)
    do(pi)
    assert not (home / ".studio.json").exists() and os.listdir(home / ".local" / "share") == ["other"] and pi.now.good


def test_an_app_cannot_claim_what_belongs_to_others(install):
    for data in (["../x"], ["/etc"], [".config"], [".ssh"], ["Documents"], [".a/../../x"], [".local/share"], [5], "x", [""], ["."], [".."], [".a/"], [".a/.."]):
        install("Bad", data=data)
        assert not apps.find(), data
        store._clear(next((Path(os.environ["PI_HOME_APPS"]).parent).glob("bad")))


def test_a_lost_connection_leaves_the_old_version(shop, pi, tmp_path):
    place = shop.publish("racing", "1.0.0")
    look(pi)
    do(pi, ("get", "racing"))
    shop.publish("racing", "1.1.0", 2000)
    look(pi)
    place.rename(tmp_path / "gone")
    now = do(pi, ("get", "racing"))
    assert not now.good and "again" in now.note and now.updates == ("racing",) and not now.waiting
    assert (tmp_path / "apps" / "racing" / "version").read_text() == "1.0.0" and os.listdir(tmp_path / "apps") == ["racing"]
    (tmp_path / "gone").rename(place)
    assert do(pi, ("get", "racing")).good and (tmp_path / "apps" / "racing" / "version").read_text() == "1.1.0"


def test_a_version_with_a_mistake_is_not_installed(shop, pi, tmp_path):
    shop.publish("racing", "1.0.0")
    look(pi)
    do(pi, ("get", "racing"))
    shop.publish("racing", "1.1.0", 2000, broken=True)
    look(pi)
    assert "mistake" in do(pi, ("get", "racing")).note and (tmp_path / "apps" / "racing" / "version").read_text() == "1.0.0"


@pytest.mark.parametrize("moment", ["before", "between", "after"])
def test_a_power_cut_while_the_versions_change_places(tmp_path, moment):
    place, target = tmp_path / "apps", tmp_path / "apps" / "racing"
    new, old = place / store.WORK / "new" / "racing", place / store.WORK / "old" / "racing"
    for folder, version in (((new, "2"), (target, "1")) if moment == "before" else ((new, "2"), (old, "1")) if moment == "between" else ((target, "2"), (old, "1"))):
        folder.mkdir(parents=True)
        (folder / "version").write_text(version)
    store.tidy(place)
    assert os.listdir(place) == ["racing"] and (target / "version").read_text() == ("2" if moment == "after" else "1")


def test_a_power_cut_while_an_app_is_removed_does_not_bring_a_half_one_back(shop, pi, tmp_path, monkeypatch):
    shop.publish("racing", "1.0.0")
    look(pi)
    do(pi, ("get", "racing"))
    with monkeypatch.context() as cut:
        cut.setattr(store, "tidy", lambda _place: None)
        do(pi, ("remove", "racing"))
    assert (tmp_path / "apps" / store.WORK).exists()
    store.tidy(tmp_path / "apps")
    assert not os.listdir(tmp_path / "apps")


def test_the_old_version_comes_back_if_the_new_one_cannot_take_its_place(tmp_path, monkeypatch):
    fresh, target = tmp_path / "apps" / store.WORK / "new" / "racing", tmp_path / "apps" / "racing"
    for folder, version in (fresh, "2"), (target, "1"):
        folder.mkdir(parents=True)
        (folder / "version").write_text(version)
    rename = Path.rename

    def fail(self, to):
        if self == fresh:
            raise OSError(5, "the card is worn out")
        return rename(self, to)

    monkeypatch.setattr(Path, "rename", fail)
    with pytest.raises(OSError):
        store._swap(fresh, target)
    assert (target / "version").read_text() == "1"


def test_what_somebody_works_on_is_left_alone(shop, pi, tmp_path, install):
    place = shop.publish("racing", "1.0.0")
    git(tmp_path / "apps", "clone", "-q", place.as_uri(), "racing")
    shop.publish("racing", "1.1.0", 2000)
    folder = tmp_path / "apps" / "racing"
    assert look(pi).mine["racing"].kind == "clone" and pi.now.updates == ("racing",)
    (folder / "version").write_text("mine")
    assert look(pi).mine["racing"].kind == "own" and not pi.now.updates
    now = do(pi, ("get", "racing"))
    assert not now.good and "stays as it is" in now.note and (folder / "version").read_text() == "mine"
    git(folder, "commit", "-aqm", "mine")
    assert look(pi).mine["racing"].kind == "own", "it is saved, but only here"
    install("By Hand")
    shop.publish("by-hand", "1.0.0")
    assert look(pi).mine["by-hand"].kind == "own" and not pi.now.updates


def test_a_copy_that_is_newer_than_the_store_stays(shop, pi, tmp_path):
    place = shop.publish("racing", "1.0.0", 1000)
    released = dict(shop.apps["racing"])
    shop.publish("racing", "1.1.0", 2000)
    git(tmp_path / "apps", "clone", "-q", place.as_uri(), "racing")
    shop.apps["racing"] = released
    assert look(pi).mine["racing"].kind == "clone" and not pi.now.updates
    shop.publish("racing", "1.2.0", 3000)
    assert look(pi).updates == ("racing",)
    assert do(pi, ("get", "racing")).mine["racing"].kind == "store"
    shop.apps["racing"] = released
    assert look(pi).updates == ("racing",), "a version that has been taken back goes here as well"


def test_pi_home_itself(shop, pi, tmp_path):
    place = shop.publish("pi-home", "1.1.0")
    store._clear(tmp_path / "pi-home")
    git(tmp_path, "clone", "-q", place.as_uri(), "pi-home")
    shop.publish("pi-home", "1.2.0", 2000)
    assert look(pi).updates == ("pi-home",) and not pi.now.restart
    now = do(pi, ("get", "pi-home"))
    assert now.restart and (tmp_path / "pi-home" / "version").read_text() == "1.2.0" and now.mine["pi-home"].version == "1.2.0"
    assert not do(pi, ("remove", "pi-home")).good and (tmp_path / "pi-home").exists()


def test_without_the_internet(shop, pi, tmp_path):
    shop.publish("racing", "1.0.0")
    look(pi)
    shop.away = True
    asleep = Store(tmp_path / "apps", home=tmp_path / "pi-home", address=LIST)
    asleep.begin()
    assert [offer.id for offer in asleep.now.offers] == ["racing"], "the list of the last time"
    asleep.step()
    assert asleep.now.note == "", "nobody has asked"
    first = asleep._next
    asleep.look()
    asleep.step()
    assert "internet" in asleep.now.note and not asleep.now.good and asleep._next > first


def test_the_store_is_quiet_while_an_app_is_on(shop, pi):
    clock = [0.0]
    pi._clock, pi._next, pi.resting = lambda: clock[0], 0.0, True
    before = len(shop.asked)
    pi.step()
    assert len(shop.asked) == before
    pi.resting = False
    pi.step()
    assert len(shop.asked) > before


def test_an_app_waits_while_something_happens_to_it(shop, pi):
    place = shop.publish("racing", "0.9.0")
    for number in range(150):   # Git tells how far it is only if there is something to do
        (place / f"track{number}").write_text(str(number))
    shop.publish("racing", "1.0.0")
    look(pi)
    pi.get("racing")
    pi.get("racing")
    assert pi.holds("racing") and pi.now.waiting == ("racing",)
    seen = []
    say = pi._say
    pi._say = lambda **facts: (say(**facts), seen.append((pi.now.doing, pi.now.share)))
    pi.step()
    assert not pi.holds("racing") and ("Downloading Racing", 0.0) in seen and any(share == 0.9 for _, share in seen) and pi.now.doing == ""


def test_the_pictures(shop, pi):
    shop.publish("racing", "1.0.0")
    file = store.cover_file(look(pi).offers[0])
    assert file.read_bytes() == b"picture"
    shop.publish("racing", "1.1.0", 2000)
    assert store.cover_file(look(pi).offers[0]).exists() and not file.exists()
    asked = len(shop.asked)
    look(pi)
    assert len(shop.asked) == asked + 1, "it has the picture already"


def test_a_picture_that_did_not_come_is_asked_for_again_soon(shop, pi):
    clock = [0.0]
    pi._clock, shop.busy = lambda: clock[0], True
    shop.publish("racing", "1.0.0")
    now = look(pi)
    assert now.offers and not now.note and not store.cover_file(now.offers[0]).exists()
    assert pi._next == store.AGAIN
    clock[0] = pi._next
    pi.step()
    assert pi._next == clock[0] + 2 * store.AGAIN, "not all the time"
    shop.busy, clock[0] = False, pi._next
    pi.step()
    assert store.cover_file(now.offers[0]).exists() and pi._next == clock[0] + store.EVERY


def test_no_space(shop, pi, monkeypatch, tmp_path):
    shop.publish("racing", "1.0.0")
    look(pi)
    monkeypatch.setattr(store.shutil, "disk_usage", lambda _path: store.shutil._ntuple_diskusage(100, 90, 10))
    now = do(pi, ("get", "racing"))
    assert "not enough space" in now.note and not os.listdir(tmp_path / "apps")


@posix
def test_packages_come_before_the_new_version(shop, pi, monkeypatch, tmp_path):
    shop.publish("racing", "1.0.0", packages=["python3-made-up"])
    look(pi)
    run, asked = subprocess.run, []

    def answer(command, **options):
        if command[0] == "/usr/bin/sudo":
            asked.append(command)
            return subprocess.CompletedProcess(command, answer.code, "", "E: no")
        if command[0] == "dpkg-query":
            return subprocess.CompletedProcess(command, 1, "python3 installed\n", "")
        return run(command, **options)

    monkeypatch.setattr(store.shutil, "which", lambda _name: "/usr/bin/x")
    monkeypatch.setattr(store.subprocess, "run", answer)
    answer.code = 1
    now = do(pi, ("get", "racing"))
    assert not now.good and "installer" not in now.note and "run once" in now.note and not os.listdir(tmp_path / "apps")
    monkeypatch.setattr(store, "HELPER", __file__)
    assert "again later" in do(pi, ("get", "racing")).note
    answer.code = 0
    assert do(pi, ("get", "racing")).good and asked[-1] == ["/usr/bin/sudo", "-n", __file__, "python3-made-up"]


def test_by_hand(shop, tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(store, "CATALOG", LIST)
    monkeypatch.setattr(store, "HOME", tmp_path / "pi-home")
    monkeypatch.setenv("PI_HOME_APPS", str(Path.home() / "apps" / "*"))
    shop.publish("racing", "1.0.0")
    assert store.main(["--get", "racing", "nothing"]) == 1
    said = capsys.readouterr()
    assert "Racing 1.0.0" in said.out and "no nothing" in said.err
    assert store.main(["--get", "racing"]) == 0 and "here already" in capsys.readouterr().out
    shop.publish("racing", "1.1.0", 2000)
    assert store.main(["--update"]) == 0 and (Path.home() / "apps" / "racing" / "version").read_text() == "1.1.0"
    shop.away = True
    assert store.main(["--update"]) == 1 and "internet" in capsys.readouterr().err
