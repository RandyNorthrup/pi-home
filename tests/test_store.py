"""The Pi Store, with a list and with apps that exist only on this computer."""

import importlib.util
import io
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
        self.folder, self.apps, self.pictures, self.asked, self.away, self.busy, self.same = folder, {}, {}, [], False, False, 0

    def publish(self, number, version, date=1000, *, code="", broken=False, files=(), **facts):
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
        for name, text in dict(files).items():
            (place / name).parent.mkdir(exist_ok=True)
            (place / name).write_text(text)
        git(place, "add", ".")
        git(place, "commit", "-q", "-m", version, date=date)
        self.apps[number] = {
            "id": number, "name": manifest["name"], "code": place.as_uri(), "version": version, "commit": git(place, "rev-parse", "HEAD"), "date": date,
            "about": "Something", "cover": f"covers/{number}.jpg", "size": 1000,
        }
        return place

    def load(self, address, most, tags=None):
        self.asked.append(address)
        if self.away:
            raise Trouble(store.OFFLINE)
        if address == LIST:
            text = json.dumps({"format": 1, "apps": list(self.apps.values())}).encode()
            if tags is not None:
                name, before = f'"{len(text)}-{sum(text)}"', tags.get(address)
                if name == before:
                    self.same += 1
                    raise store.Same
                tags[address] = name
            return text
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


def test_a_short_problem_of_the_store_is_not_seen(monkeypatch):
    problems, slept = [503, 502], []

    def answer(_request, timeout):
        if problems:
            raise store.urllib.error.HTTPError("x", problems.pop(0), "Backend.max_conn reached", None, None)
        return io.BytesIO(b"here")
    monkeypatch.setattr(store.urllib.request, "urlopen", answer)
    monkeypatch.setattr(store.time, "sleep", slept.append)
    assert load("https://example.org/x", 10) == b"here" and slept == [1.0, 3.0]
    problems, slept[:] = [404, 503], []
    with pytest.raises(Trouble):
        load("https://example.org/x", 10)
    assert not slept, "it is really not there"


def test_the_other_computers_of_github_help_out(monkeypatch):
    """Those for single files had a problem for hours on 2026-12-26, with "Backend.max_conn reached"."""
    asked, slept, codes = [], [], {store.RAW: 503, store.FILES: 0}

    class Answer(io.BytesIO):
        headers = {"ETag": '"two"'}

    def answer(request, timeout):
        asked.append((request.full_url, request.headers.get("Accept"), request.headers.get("If-none-match")))
        code = next(code for begin, code in codes.items() if request.full_url.startswith(begin))
        if code:
            raise store.urllib.error.HTTPError("x", code, "Backend.max_conn reached", None, None)
        return Answer(b"list")
    monkeypatch.setattr(store.urllib.request, "urlopen", answer)
    monkeypatch.setattr(store.time, "sleep", slept.append)
    first, second = "https://raw.githubusercontent.com/a/pi-store/main/covers/x.jpg", "https://api.github.com/repos/a/pi-store/contents/covers/x.jpg?ref=main"
    tags = {first: '"one"'}
    assert load(first, 10, tags) == b"list" and not slept and tags == {first: '"one"', second: '"two"'}
    assert asked == [(first, None, '"one"'), (second, "application/vnd.github.raw+json", None)]
    codes[store.FILES] = 304
    with pytest.raises(store.Same):
        load(first, 10, tags)
    assert asked[-1][2] == '"two"' and not slept
    codes[store.FILES], asked[:] = 403, []
    with pytest.raises(Trouble, match="problem right now"):
        load(first, 10)
    assert slept == [1.0, 3.0] and len(asked) == 6, "too many files for one hour, so it is up to the first one"
    codes[store.RAW], asked[:] = 404, []
    with pytest.raises(Trouble):
        load(first, 10)
    assert len(asked) == 1, "it is really not there"
    assert store.ways(store.CATALOG)[1][0] == "https://api.github.com/repos/RandyNorthrup/pi-store/contents/catalog.json?ref=main"
    assert len(store.ways("https://example.org/a/b/c/d")) == 1


def test_whose_fault_it_is(monkeypatch, tmp_path):
    monkeypatch.setattr(store, "PAUSES", (0,))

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


def test_python_translates_an_app_before_its_first_start(shop, pi, tmp_path):
    ran = "import pathlib\npathlib.Path(__file__).with_name('ran').touch()\n"
    shop.publish("racing", "1.0.0", files={"racing.py": ran, "tests/test_racing.py": ran, "broken.py": "if"})
    look(pi)
    assert do(pi, ("get", "racing")).note == "Racing is installed."
    folder = tmp_path / "apps" / "racing"
    assert pi.now.mine["racing"].kind == "store", "it is no change that somebody has made, also if the app does not tell Git to ignore it"
    assert {file.name.split(".")[0] for file in folder.rglob("*.pyc")} == {"racing", "__main__"} and not (folder / "ran").exists(), "and runs nothing of it"
    source = importlib.util.cache_from_source(folder / "racing.py")
    assert int.from_bytes(Path(source).read_bytes()[8:12], "little") == int((folder / "racing.py").stat().st_mtime), "it still counts where the app lies now"


def test_what_an_app_remembers_goes_only_if_somebody_wants_that(shop, pi):
    shop.publish("studio", "1.0.0", data=[".studio.json", ".local/share/studio"])
    look(pi)
    do(pi, ("get", "studio"))
    home = Path.home()
    (home / ".local" / "share" / "studio" / "deep").mkdir(parents=True)
    (home / ".local" / "share" / "other").mkdir()
    (home / ".local" / "share" / "studio" / "deep" / "visuals").write_bytes(b"x" * 1000)
    (home / ".studio.json").write_text("{}")
    assert [path.name for path in store.kept(pi.now.mine["studio"].data)] == [".studio.json", "studio"]
    pi.remove("studio", data=True)
    do(pi)
    assert not (home / ".studio.json").exists() and os.listdir(home / ".local" / "share") == ["other"] and pi.now.good


def test_an_app_cannot_claim_what_belongs_to_others(install):
    for data in (["../x"], ["/etc"], [".config"], [".ssh"], ["Documents"], [".a/../../x"], [".local/share"], [5], "x", [""], ["."], [".."], [".a/"], [".a/.."],
                 [".ssh/bad"], [".bashrc"], [".local/bin"], [".local/bin/bad"], [".config/systemd/bad"], [".other.json"], [".config/other"], [".pi_home_bad.json"]):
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
    new, old = place / store.WORK / "new-1" / "racing", place / store.WORK / "old-2" / "racing"
    for folder, version in (((new, "2"), (target, "1")) if moment == "before" else ((new, "2"), (old, "1")) if moment == "between" else ((target, "2"), (old, "1"))):
        folder.mkdir(parents=True)
        (folder / "version").write_text(version)
    assert store.tidy(place) == (moment == "between")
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
    fresh, target = tmp_path / "apps" / store.WORK / "new-1" / "racing", tmp_path / "apps" / "racing"
    for folder, version in (fresh, "2"), (target, "1"):
        folder.mkdir(parents=True)
        (folder / "version").write_text(version)
    rename = Path.rename

    def fail(self, to):
        if self == fresh:
            raise OSError(5, "the card is worn out")
        return rename(self, to)

    monkeypatch.setattr(store, "_exchange", lambda *_: False)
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


@pytest.fixture()
def racing(shop, pi, tmp_path):
    """An app from the store, for which there is an update."""
    shop.publish("racing", "1.0.0")
    look(pi)
    do(pi, ("get", "racing"))
    shop.publish("racing", "1.1.0", 2000)
    assert look(pi).updates == ("racing",)
    return tmp_path / "apps" / "racing"


def test_work_in_a_copy_of_the_store_is_never_lost(pi, racing):
    (racing / "version").write_text("mine")
    now = do(pi, ("get", "racing"))     # what the store knows is older than this change
    assert not now.good and "stays as it is" in now.note and (racing / "version").read_text() == "mine" and now.mine["racing"].kind == "own" and not now.updates
    git(racing, "stash")
    assert look(pi).mine["racing"].kind == "own", "it is only put aside"
    git(racing, "stash", "pop")
    git(racing, "commit", "-aqm", "mine")
    assert look(pi).mine["racing"].kind == "own", "it is saved, but not on a branch"
    git(racing, "reset", "-q", "--hard", "HEAD~0")
    assert "stays as it is" in do(pi, ("get", "racing")).note and (racing / "version").read_text() == "mine"


def test_nothing_is_removed_without_telling_what_is_lost(pi, racing):
    assert "again in the Pi Store" in store.losses(pi.now, "racing")
    (racing / "notes.txt").write_text("mine")
    now = do(pi, ("remove", "racing"))
    assert not now.good and "nothing has been removed" in now.note and (racing / "notes.txt").exists()
    assert "gone for good" in store.losses(now, "racing")
    assert do(pi, ("remove", "racing")).good and not racing.exists(), "now they know"


def test_a_folder_that_is_no_app_right_now(shop, pi, racing):
    (racing / "pi-home.json").write_text("{ a mistake")
    assert "racing" not in look(pi).mine
    now = do(pi, ("get", "racing"))
    assert not now.good and "stays as it is" in now.note and (racing / "pi-home.json").read_text() == "{ a mistake"


def test_files_that_git_ignores_come_along(shop, pi, tmp_path):
    place = shop.publish("racing", "1.0.0")
    (place / ".gitignore").write_text("*.local\n__pycache__/\nown/\nlater\n")
    shop.publish("racing", "1.0.1")
    look(pi)
    do(pi, ("get", "racing"))
    folder = tmp_path / "apps" / "racing"
    for name in "key.local", "own/deep/tune", "own/__pycache__/x.pyc", "pi_home/__pycache__/x.pyc", "pi_home/a.local", "later":
        (folder / name).parent.mkdir(parents=True, exist_ok=True)
        (folder / name).write_text(f"mine: {name}")
    (place / "later").write_text("the app has this now")
    git(place, "add", "-f", "later")
    shop.publish("racing", "1.1.0", 2000)
    look(pi)
    assert do(pi, ("get", "racing")).good and (folder / "version").read_text() == "1.1.0"
    for name in "key.local", "own/deep/tune", "pi_home/a.local":
        assert (folder / name).read_text() == f"mine: {name}"
    assert (folder / "later").read_text() == "the app has this now" and not [*folder.rglob("x.pyc")]


def test_another_app_with_the_same_name(shop, pi, tmp_path):
    shop.publish("racing", "2.0.0", 5000)
    fork = Shop(tmp_path / "elsewhere").publish("racing", "0.1.0", 1000)
    git(tmp_path / "apps", "clone", "-q", fork.as_uri(), "racing")
    now = look(pi)
    assert now.mine["racing"].kind == "clone" and not now.updates and "not in the Pi Store" in store.losses(now, "racing")
    assert "stays as it is" in do(pi, ("get", "racing")).note and (tmp_path / "apps" / "racing" / "version").read_text() == "0.1.0"


@pytest.mark.parametrize("address", ["https://github.com/Some/App", "https://github.com/some/app.git", "git@github.com:Some/App.git", "ssh://git@github.com/some/app", "https://www.github.com/some/app/"])
def test_the_same_place_in_other_words(address):
    assert store._place(address) == "https://github.com/some/app" != store._place("https://github.com/other/app")


@posix
def test_a_link_to_a_folder_is_only_a_link(shop, pi, tmp_path):
    place = shop.publish("racing", "1.0.0")
    (tmp_path / "apps" / "racing").symlink_to(place)
    assert look(pi).mine["racing"].kind == "own"
    assert do(pi, ("remove", "racing")).good and not os.listdir(tmp_path / "apps") and (place / "version").exists()


@posix
def test_only_one_program_at_a_time_changes_apps(pi, racing, tmp_path):
    code = "import fcntl, sys, time; file = open(sys.argv[1], 'w'); fcntl.flock(file, fcntl.LOCK_EX); print('it is mine', flush=True); time.sleep(1.5)"
    with subprocess.Popen([sys.executable, "-c", code, str(store.CACHE.parent / "store.lock")], stdout=subprocess.PIPE) as other:
        other.stdout.readline()
        half = tmp_path / "apps" / store.WORK / "new-x" / "other"
        half.mkdir(parents=True)
        Store(tmp_path / "apps", home=tmp_path / "pi-home", address=LIST).begin()
        assert half.exists(), "the other program is just putting it together"
        said = []
        store.fetch(pi.now.offer("racing"), racing, lambda words, _share: said.append((words, other.poll())))
        assert "Waiting" in said[0][0] and next(code for words, code in said if "Downloading" in words) == 0
    assert (racing / "version").read_text() == "1.1.0" and not half.exists()


@posix
def test_two_folders_change_places_in_one_step(tmp_path):
    for name in "one", "two":
        (tmp_path / name).mkdir()
        (tmp_path / name / name).write_text("")
    assert store._exchange(tmp_path / "one", tmp_path / "two") and os.listdir(tmp_path / "one") == ["two"] and os.listdir(tmp_path / "two") == ["one"]
    assert not store._exchange(tmp_path / "one", tmp_path / "none") and (tmp_path / "one").exists()


def test_without_that_step_it_takes_two(pi, racing, monkeypatch):
    monkeypatch.setattr(store, "_exchange", lambda *_: False)
    assert do(pi, ("get", "racing")).good and (racing / "version").read_text() == "1.1.0" and os.listdir(racing.parent) == ["racing"]


def test_an_app_that_somebody_has_copied_is_noticed(pi, shop, tmp_path):
    def copy(number):
        (tmp_path / "apps" / number).mkdir(parents=True)
        (tmp_path / "apps" / number / "pi-home.json").write_text('{"name": "Mine", "command": ["python3", "x.py"]}')
    copy("mine")
    pi.step()
    assert "mine" not in pi.now.mine
    pi.rest()
    pi.step()
    assert pi.now.mine["mine"].kind == "own", "after another app has ended, which is when the home screen shows it as well"
    copy("too")
    shop.away = True
    now = look(pi)
    assert now.failed and "too" in now.mine, "that needs no internet"
    shop.away = False
    assert not look(pi).failed


def test_an_app_that_comes_back_after_a_power_cut_is_shown(pi, racing, tmp_path):
    (racing.parent / store.WORK / "old-1").mkdir(parents=True)
    racing.rename(racing.parent / store.WORK / "old-1" / "racing")
    again = Store(tmp_path / "apps", home=tmp_path / "pi-home", address=LIST)
    again.begin()
    assert again.now.changes == 1 and "racing" in again.now.mine and (racing / "version").exists()


def test_what_cannot_be_deleted_is_in_nobodys_way(pi, racing, monkeypatch):
    clear = store._clear
    monkeypatch.setattr(store, "_clear", lambda path: clear(path) if store.WORK not in str(path) else False)
    now = do(pi, ("get", "racing"))
    assert now.good and now.mine["racing"].version == "1.1.0" and now.note == "Racing is now version 1.1.0."
    monkeypatch.setattr(store, "_clear", clear)
    assert store.tidy(racing.parent) is False and os.listdir(racing.parent) == ["racing"] and (racing / "version").read_text() == "1.1.0"


@posix
def test_locked_folders_are_deleted_and_links_are_not_followed(tmp_path):
    outside, folder = tmp_path / "outside", tmp_path / "folder"
    outside.write_text("")
    outside.chmod(0o400)
    (folder / "locked" / "deep").mkdir(parents=True)
    (folder / "locked" / "deep" / "file").write_text("")
    (folder / "locked" / "link").symlink_to(outside)
    (folder / "locked").chmod(0)
    os.link(outside, folder / "same")
    assert store._clear(folder) and not folder.exists() and outside.stat().st_mode & 0o777 == 0o400


@pytest.mark.skipif(sys.platform == "win32" or not hasattr(os, "getuid") or os.getuid() == 0, reason="needs a folder that may not be written")
def test_what_is_around_a_folder_stays_as_it_is(tmp_path):
    (tmp_path / "around" / "folder").mkdir(parents=True)
    (tmp_path / "around").chmod(0o555)
    assert not store._clear(tmp_path / "around" / "folder") and (tmp_path / "around").stat().st_mode & 0o777 == 0o555
    (tmp_path / "around").chmod(0o755)


def test_a_running_app_is_left_alone(pi, racing):
    assert pi.play("racing")
    now = do(pi, ("get", "racing"), ("remove", "racing"))
    assert not now.good and "end it first" in now.last and not now.note and not now.waiting and (racing / "version").read_text() == "1.0.0"
    pi.rest()
    pi.get("racing")
    assert not pi.play("racing"), "it is just being updated"
    assert do(pi).good and pi.play("racing")


def test_a_card_that_cannot_be_written(shop, pi, monkeypatch, tmp_path):
    shop.publish("racing", "1.0.0")
    (tmp_path / "file").write_text("")
    monkeypatch.setattr(store, "CACHE", tmp_path / "file" / "store")
    pi._next = 0.0
    pi.step()
    assert [offer.id for offer in pi.now.offers] == ["racing"] and not pi.now.note, "the display stays dark"


def test_strange_texts_and_numbers():
    good = {"id": "a", "name": "A\0\ud800 \x1b[1mB", "code": "https://github.com/x/a", "version": "1.2.0", "commit": "a" * 40, "date": 5, "about": "x\0y", "needs": 5}
    offer = store.read_offer(good)
    assert (offer.name, offer.about, offer.needs) == ("A [1mB", "xy", "")
    for wrong in {"size": 10 ** 400}, {"date": -1}, {"date": 2 ** 70}, {"date": True}, {"name": "\0"}:
        with pytest.raises(ValueError):
            store.read_offer({**good, **wrong})
    with pytest.raises(Trouble, match="cannot be read"):
        store.read_list("[" * 100_000)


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
    pi._clock, pi._next = lambda: clock[0], 0.0
    assert pi.play("other")
    before = len(shop.asked)
    pi.step()
    assert len(shop.asked) == before
    pi.rest()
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
    monkeypatch.setattr(store, "HELPER", str(tmp_path / "not there"))       # on a Raspberry Pi with Pi Home it is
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


# -- how much room, and nothing twice ------------------------------------------------------
def disk(monkeypatch, free, total=100_000_000_000):
    monkeypatch.setattr(store.shutil, "disk_usage", lambda _path: store.shutil._ntuple_diskusage(total, total - free, free))


def test_the_list_only_comes_when_it_has_changed(shop, pi, tmp_path):
    shop.publish("racing", "1.0.0")
    assert look(pi).offers and shop.same == 0
    assert look(pi).offers and shop.same == 1 and pi.now.checked
    again = Store(tmp_path / "apps", home=tmp_path / "pi-home", address=LIST)
    again.begin()
    assert [offer.id for offer in look(again).offers] == ["racing"] and shop.same == 2, "it is still known after a restart"
    shop.publish("racing", "1.1.0", 2000)
    assert look(again).offers[0].version == "1.1.0" and shop.same == 2
    (tmp_path / "store" / "catalog.json").write_text("{")
    lost = Store(tmp_path / "apps", home=tmp_path / "pi-home", address=LIST)
    lost.begin()
    assert look(lost).offers and shop.same == 2, "without the list itself its name is of no use"


def test_a_server_that_says_nothing_has_changed(monkeypatch):
    asked = []

    class Answer(io.BytesIO):
        headers = {"ETag": '"one"'}

    def answer(request, timeout):
        asked.append(request.headers.get("If-none-match"))
        if asked[-1] == '"one"':
            raise store.urllib.error.HTTPError("x", 304, "Not Modified", None, None)
        return Answer(b"list")
    monkeypatch.setattr(store.urllib.request, "urlopen", answer)
    tags = {}
    assert load("https://example.org/x", 10, tags) == b"list" and tags == {"https://example.org/x": '"one"'}
    with pytest.raises(store.Same):
        load("https://example.org/x", 10, tags)
    assert asked == [None, '"one"']


def packs(folder):
    return sum(file.stat().st_size for file in (folder / ".git" / "objects").rglob("*") if file.is_file())


def test_an_update_only_brings_what_has_changed(shop, pi, tmp_path, monkeypatch):
    place = shop.publish("racing", "1.0.0")
    (place / "film").write_bytes(os.urandom(1_000_000))
    shop.publish("racing", "1.0.1")
    look(pi)
    do(pi, ("get", "racing"))
    folder, came, git_of_store = tmp_path / "apps" / "racing", [], store.git
    assert packs(folder) > 1_000_000

    def listen(where, *words, **options):
        said = git_of_store(where, *words, **options)
        if words[0] == "fetch":
            came.append(packs(where))
        return said
    monkeypatch.setattr(store, "git", listen)
    (place / "second").write_bytes(os.urandom(50_000))
    shop.publish("racing", "1.1.0", 2000)
    look(pi)
    now = do(pi, ("get", "racing"))
    assert now.good and now.mine["racing"].version == "1.1.0" and now.mine["racing"].kind == "store"
    assert len(came) == 1 and 50_000 < came[0] < 100_000, "the film was here already"
    assert (folder / "film").stat().st_size == 1_000_000 and (folder / "second").exists()
    assert not (folder / ".git" / "objects" / "info" / "alternates").exists() and git(folder, "rev-list", "--count", "HEAD") == "1", "no history"
    assert git(folder, "fsck", "--full") == "" and 1_000_000 < packs(folder) < 1_200_000 and git(folder, "for-each-ref") == ""
    (place / "film").unlink()
    shop.publish("racing", "1.2.0", 3000)
    look(pi)
    assert do(pi, ("get", "racing")).good and packs(folder) < 100_000, "what only the old version needed is gone"


def test_an_update_comes_as_a_whole_if_the_old_version_is_damaged(shop, pi, racing):
    for file in (racing / ".git" / "objects" / "pack").glob("*.pack"):
        file.chmod(0o600)
        file.write_bytes(b"")
    mine = store.replace(pi.now.mine["racing"], kind="store")
    assert not store._download_changes(pi.now.offer("racing"), racing, store._room(racing.parent, "new"), lambda *_: None)
    assert mine.folder == racing


def test_what_an_app_costs(shop, pi, monkeypatch):
    shop.publish("racing", "1.0.0")
    shop.apps["racing"].update(size=50_000_000, download=20_000_000, packages=["one", "two"])
    look(pi)
    disk(monkeypatch, 1_000_000_000)
    monkeypatch.setattr(store, "missing", list)
    monkeypatch.setattr(store.debian, "cost", lambda _names: (30_000_000, 90_000_000))
    pi.weigh("racing", "nothing")
    pi.step(), pi.step()
    cost = pi.now.costs["racing"]
    assert (cost.download, cost.after, cost.needed, cost.lacking) == (50_000_000, 160_000_000, 150_000_000 + 120_000_000 + store.SPARE, 0) and "nothing" not in pi.now.costs
    assert cost.words() == "Downloads about 50 MB, and then takes about 160 MB on the card, with what it needs from Raspberry Pi OS."
    pi.weigh("racing")
    assert not pi._asked, "that is known for a while"
    disk(monkeypatch, 500_000_000)
    look(pi)
    now = do(pi, ("get", "racing"))
    assert not now.good and now.lacking == 70_000_000 and now.note == "There is not enough space on the SD card for Racing. 70 MB are missing."
    pi.weigh("racing")
    pi.step()
    assert pi.now.costs["racing"].lacking == 70_000_000 and "70 MB are missing" in pi.now.costs["racing"].shortage("Racing")
    monkeypatch.setattr(store.debian, "cost", lambda _names: None)
    pi._weighed.clear()
    pi.weigh("racing")
    pi.step()
    assert "not known yet" in pi.now.costs["racing"].words(), "nobody promises what they do not know"


def test_what_an_update_costs(shop, pi, racing, monkeypatch):
    shop.apps["racing"].update(size=5_000_000, packages=[])
    look(pi)
    pi.weigh("racing")
    pi.step()
    cost = pi.now.costs["racing"]
    assert cost.update and cost.words().startswith("Downloads up to 5 MB, and then takes about ") and "more than before." in cost.words()
    assert "less than before" in store.Cost(1, -5_000_000, 0, update=True).words() and "as much room as before" in store.Cost(1, 5, 0, update=True).words()


def test_which_packages_an_app_needs_that_is_not_here(shop, pi, monkeypatch):
    shop.publish("racing", "1.0.0")
    (offer,) = look(pi).offers
    asked = []

    def answer(address, _most, _tags=None):
        asked.append(address)
        return answer.text
    monkeypatch.setattr(store, "load", answer)
    offer = store.replace(offer, code="https://github.com/x/racing")
    for answer.text, names in (b'{"packages": ["python3-av"]}', ("python3-av",)), (b"{}", ()), (b"[", None), (b"[]", None), (b'{"packages": ["-y"]}', None):
        assert store.needs(offer) == names
    assert asked[0] == f"https://raw.githubusercontent.com/x/racing/{offer.commit}/pi-home.json"
    assert store.needs(store.replace(offer, packages=("a",))) == ("a",) and store.needs(store.replace(offer, id="pi-home")) == () and len(asked) == 5


def test_packages_that_only_this_app_needed_go_with_it(shop, pi, monkeypatch, tmp_path):
    shop.publish("racing", "1.0.0", packages=["one", "two"])
    shop.publish("studio", "1.0.0", packages=["two"])
    monkeypatch.setattr(store, "missing", lambda _names: [])
    monkeypatch.setattr(store.debian, "missing", lambda _names: [])
    monkeypatch.setattr(store.debian, "going", lambda names, _apps, without: (tuple(names), 5_000_000))
    asked = []
    monkeypatch.setattr(store.debian, "clean", asked.append)
    look(pi)
    do(pi, ("get", "racing", "studio"))
    store.debian.LIST.write_text("one\ntwo\ngit\n")
    pi.weigh("racing", going=True)
    pi.step()
    assert pi.now.goes["racing"] == ((), 0), "without the helper nothing can go"
    Path(store.debian.HELPER).write_text("")
    pi._weighed.clear()
    pi.weigh("racing", going=True)
    pi.step()
    assert pi.now.goes["racing"] == (("one",), 5_000_000)
    assert store.farewell(pi.now.goes["racing"]) == "What only this app needs from Raspberry Pi OS goes as well, 5 MB: one." and store.farewell(None) == ""
    assert store.farewell((("a", "b", "c", "d"), 1000)).endswith(": a, b and 2 others.")
    assert do(pi, ("remove", "racing")).good and not asked, "nobody has said that they go"
    do(pi, ("get", "racing"))
    pi.remove("racing", packages=True)
    assert do(pi).good and asked == ["packages"]
    do(pi, ("get", "racing"))
    pi.remove("studio", packages=True)
    do(pi)
    assert asked == ["packages"], "the other one needs it still"
