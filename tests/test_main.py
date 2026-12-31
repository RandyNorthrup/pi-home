"""Running apps, and coming back."""

import os
from pathlib import Path
import signal
import sys
import threading
import time
from types import SimpleNamespace

import pygame
import pytest

from pi_home import apps, main, network
from pi_home.main import Home
from pi_home.settings import Settings

posix = pytest.mark.skipif(sys.platform == "win32", reason="groups of processes")


@pytest.fixture()
def home():
    home = Home(Settings(), port=0, hidden=True)
    yield home
    home.over.set()
    home.button.close()
    home.store.close()
    home.desk.close()
    home.watch.close()


def app(install, code, **facts):
    install("Test", code, **facts)
    return apps.find()[0]


def test_without_a_display_some_phones_need_no_code(home, monkeypatch):
    here = SimpleNamespace(display=lambda: False, awake=lambda: 60.0)
    monkeypatch.setattr(main, "presence", here)
    monkeypatch.setattr(home, "net", SimpleNamespace(now=network.Now(hotspot=True, portal="192.168.4.1:8080", bluetooth="192.168.5.1")))
    assert home._is_free("10.0.0.7"), "the first one after the power came"
    home.watch.phones.keep("KEY", "iPhone")
    assert not home._is_free("10.0.0.7"), "but only the first one"
    assert home._is_free("192.168.4.20") and home._is_free("192.168.5.20"), "the hotspot has a password, and a paired phone has been let in before"
    home.watch.phones.forget()
    here.awake = lambda: 3600.0
    assert not home._is_free("10.0.0.7"), "and not for ever"
    here.display = lambda: True
    assert not home._is_free("192.168.4.20"), "guests in the hotspot look at the display for the code"


def test_an_app_runs_in_its_folder_and_knows_that_there_is_a_home_screen(home, install):
    code = "import os; open('seen', 'w').write(os.environ['PI_HOME'] + os.environ['COLOR'])"
    test = app(install, code, environment={"COLOR": "blue"})
    assert home.play(test) == "" and (test.folder / "seen").read_text() == "1blue" and home.settings.running == ""


def test_what_went_wrong_is_told(home, install, tmp_path, monkeypatch):
    assert "could not start" in home.play(app(install, "raise SystemExit(3)"))
    monkeypatch.setattr(main, "AT_ONCE", 0.0)
    assert "because of an error" in home.play(apps.find()[0])
    install("Broken", command=[str(tmp_path / "missing")])
    assert home.play(apps.find()[0]) == "Broken cannot be started." and home.settings.running == ""


def test_the_home_button_ends_an_app(home, install):
    test = app(install, "import time; open('on', 'w').close(); time.sleep(60)")

    def press():
        while not (test.folder / "on").exists() or Settings().running != "test":        # after a power cut it goes on with this
            time.sleep(0.02)
        home.button.pressed.set()

    threading.Thread(target=press).start()
    began = time.monotonic()
    assert home.play(test) == "" and time.monotonic() - began < 20 and Settings().running == ""


APP = """import os, socket, time
line = socket.socket(fileno=int(os.environ["PI_HOME_DISPLAY"]))
open("loading", "w").close()
time.sleep(0.4)
line.send(b"."); line.settimeout(5)
open("answer", "wb").write(line.recv(1))"""


@posix
def test_the_picture_of_an_app_stays_until_the_app_is_ready(home, install):
    test, seen = app(install, APP, handover=True), []

    class Screen:
        def __init__(self):
            self.pen = self

        def wait(self, _dt):
            seen.append("wait")
            assert near.is_loading()

        def finish(self):
            answer = test.folder / "answer"
            assert not answer.exists() or not answer.stat().st_size, "the app has the display already"

        def close(self):
            seen.append("close")

    pygame.display.init()
    home.stage, near, before = (Screen(), Screen()), main.Nearby(home), time.monotonic()
    assert home.play(test) == "" and home.stage is None and not near.is_loading()
    assert home.given >= before + 0.4, "it counts from when the app has got the display, and not from its start"
    assert (test.folder / "answer").read_bytes() == b"." and len(seen) > 5 and seen[-2:] == ["close", "close"] and set(seen[:-2]) == {"wait"}


class Growing:
    """The home screen while the tile of an app grows. It is not there for as long as the real one, but for ``frames`` pictures."""

    pads = SimpleNamespace(idle=0.0)

    def __init__(self, app, frames=3):
        self.apps, self.leaving, self.panel, self.shop, self.tile, self.result, self.frames, self.pen, self.waited = [app], [app, 0.0], None, None, None, None, frames, self, 0

    def frame(self, dt):
        self.frames -= 1
        if self.frames <= 0:
            self.result = "start", self.leaving[0]

    def wait(self, _dt):
        self.waited += 1

    def finish(self):
        pass

    def close(self):
        pass


@pytest.fixture()
def grows(home, monkeypatch):
    """``grows(app, frames)``: this app is chosen. Returns the screen."""
    def choose(app, frames=3):
        screen = Growing(app, frames)
        monkeypatch.setattr(main, "Screen", lambda *_, **__: screen)
        monkeypatch.setattr(main, "Page", lambda *_, **__: SimpleNamespace(close=lambda: None, renew=lambda apps: None, starting=""))

        def run(screen, ask):
            while screen.result is None:
                time.sleep(0.05)
                screen.frame(0.05)
                ask()
            return screen.result
        monkeypatch.setattr(main, "run", run)
        pygame.display.init()
        return screen
    return choose


@posix
def test_the_program_of_an_app_loads_already_while_its_tile_grows(home, install, grows):
    test = app(install, APP, handover=True)
    grows(test, 20)
    assert home.show([test], "", "") == ("start", test)
    assert (test.folder / "loading").exists() and not (test.folder / "answer").read_bytes(), "it has to wait for the display"
    child = home.child
    assert home.early[0] is test and home.store.playing == "test" and home.settings.running == "", "nothing is written to the card meanwhile"
    assert home.play(test) == "" and child.returncode == 0 and home.child is None and home.early is None
    assert (test.folder / "answer").read_bytes() == b"." and not home.store.playing


@posix
def test_an_app_that_does_not_ask_for_the_display_starts_after_the_tile(home, install, grows):
    test = app(install, "open('on', 'w').close()")
    grows(test, 10)
    assert home.show([test], "", "") == ("start", test)
    assert home.early is None and home.child is None and not (test.folder / "on").exists()
    assert home.play(test) == "" and (test.folder / "on").exists()


@posix
def test_an_app_that_loads_ends_with_the_system(home, install, grows, monkeypatch):
    test = app(install, "import time; open('on', 'w').close(); time.sleep(60)", handover=True)
    screen = grows(test, 1000)
    ends = []
    monkeypatch.setattr(home, "end", lambda child, end=home.end: (ends.append(child), end(child)))
    threading.Timer(1.0, home.stop).start()
    monkeypatch.setattr(main.shelf, "find", lambda: [test])
    home.run()
    assert screen.result == ("end", None) and ends[0].poll() is not None and home.child is None and not home.store.playing


@posix
def test_a_program_that_cannot_start_is_told_after_the_tile(home, install, grows, tmp_path):
    install("Broken", command=[str(tmp_path / "missing")], handover=True)
    test = apps.find()[0]
    grows(test, 5)
    assert home.show([test], "", "") == ("start", test)
    assert home.play(test) == "Broken cannot be started." and home.settings.running == "" and home.stage is None and not home.store.playing


@posix
def test_a_slow_card_does_not_stop_the_picture(home, install, monkeypatch):
    test, seen, change = app(install, APP, handover=True), [], home.settings.change

    def slow(**values):
        if values["running"]:
            time.sleep(1)
        seen.append(values["running"])
        change(**values)
    monkeypatch.setattr(home.settings, "change", slow)
    screen = SimpleNamespace(wait=lambda dt: seen.append("wait"), close=lambda: seen.append("close"), pen=SimpleNamespace(finish=lambda: None))
    pygame.display.init()
    home.stage = screen, screen
    assert home.play(test) == "" and seen[0] == "wait" and seen[-2:] == ["test", ""] and Settings().running == ""


@posix
def test_an_app_that_never_asks_gets_the_display_anyway(home, install, monkeypatch):
    monkeypatch.setattr(main, "LOADING", 0.3)
    assert home.play(app(install, "import time; time.sleep(1)", handover=True)) == ""
    install("Bad", "raise SystemExit(1)", handover=True)
    assert home.play(apps.find()[0]) == "Bad could not start."


@posix
def test_an_app_that_does_not_listen_and_its_helpers_are_ended(home, install, monkeypatch):
    monkeypatch.setattr(main, "PATIENCE", 0.5)
    test = app(install, """import os, signal, subprocess, sys, time
signal.signal(signal.SIGTERM, signal.SIG_IGN)
helper = subprocess.Popen([sys.executable, "-c", "import signal, time; signal.signal(signal.SIGTERM, signal.SIG_IGN); time.sleep(60)"])
open("on", "w").write(str(helper.pid)); time.sleep(60)""")

    def press():
        while not (test.folder / "on").exists() or not (test.folder / "on").read_text():
            time.sleep(0.02)
        home.button.pressed.set()

    threading.Thread(target=press).start()
    assert home.play(test) == ""
    time.sleep(0.2)
    helper = (test.folder / "on").read_text()
    try:
        with open(f"/proc/{helper}/stat") as file:
            assert file.read().split(")")[1].split()[0] == "Z"
    except FileNotFoundError:
        pass


def test_the_system_ends_everything_and_the_app_goes_on_afterwards(home, install):
    test = app(install, "import time; time.sleep(60)")
    threading.Timer(1.0, home.stop).start()
    assert home.play(test) == "" and Settings().running == "test"


@pytest.fixture()
def shown(home, monkeypatch):
    """The home screen without a display. It takes the next answer of a list."""
    seen, answers = [], []

    def show(found, focus, message):
        seen.append((focus, message))
        if not answers:
            home.over.set()
            return None
        return answers.pop(0)

    monkeypatch.setattr(home, "show", show)
    return seen, answers


def test_from_the_home_screen_to_an_app_and_back(home, install, shown):
    seen, answers = shown
    test = app(install, "raise SystemExit(1)")
    answers += [("start", test)]
    home.run()
    assert seen == [("", ""), ("test", "Test could not start.")]


@pytest.mark.parametrize("start, runs", [("home", False), ("last", True)])
def test_after_a_power_cut(home, install, shown, start, runs):
    seen, _ = shown
    test = app(install, "open('on', 'w').close()")
    home.settings.change(start=start, running="test")
    home.run()
    assert (test.folder / "on").exists() == runs and seen[0][0] == "test"


def test_turning_off(home, shown, monkeypatch):
    seen, answers = shown
    asked = []

    def power(how):
        asked.append(how)
        if len(asked) == 2:
            home.over.set()
        return len(asked) == 2

    monkeypatch.setattr(home, "power", power)
    answers += [("power", "poweroff"), ("power", "reboot")]
    home.run()
    assert asked == ["poweroff", "reboot"] and seen == [("", ""), ("", "The system did not allow that.")]


def test_ending_is_a_signal(home):
    if os.name == "posix":
        signal.signal(signal.SIGTERM, home.stop)
        os.kill(os.getpid(), signal.SIGTERM)
        assert home.over.wait(1)


def test_apps_are_told_where_the_network_is(install, monkeypatch, tmp_path):
    monkeypatch.setenv("RUNTIME_DIRECTORY", str(tmp_path))
    monkeypatch.setattr(main.Keeper, "start", lambda self: None)
    network.REDIRECT.write_text("")
    home = Home(Settings(), port=0, hidden=True)
    test = app(install, "import os; open('said', 'w').write(os.environ['PI_HOME_NETWORK'])")
    assert not home.play(test) and (test.folder / "said").read_text() == str(tmp_path / "pi_home_network.json")
    assert home.door is not None
    home.button.close()


def test_apps_are_told_where_the_files_are_and_how_a_phone_brings_more(home, install):
    code = """import os, urllib.request
page = os.environ["PI_HOME_FILES_PAGE"]
urllib.request.urlopen("http://127.0.0.1" + page.partition("#")[0]).read(10)
open(os.path.join(os.environ["PI_HOME_FILES"], "Games", "seen"), "w").write(page)"""
    test = app(install, code, folders=[{"path": "Games/NES", "title": "Nintendo (NES)", "types": [".nes"]}])
    home.files.prepare([test])
    while not home.desk.port:
        time.sleep(0.01)
    assert home.play(test) == "" and not home.files.playing
    page = (home.files.place / "Games" / "seen").read_text()
    assert page.startswith(f":{home.desk.port}/#") and len(page.partition("#")[2]) == 16, "the page for files answers while the app is on"
    assert home.files.place == Path.home() / "Files" and (home.files.place / "Games" / "NES").is_dir()


def test_apps_with_a_page_of_their_own_can_lead_to_the_picture(home, install, monkeypatch):
    test = app(install, "import os; open('said', 'w').write(os.environ.get('PI_HOME_WATCH_PAGE', 'nowhere'))")
    monkeypatch.setattr(type(home.watch), "on", True)
    assert not home.play(test) and (test.folder / "said").read_text() == f":{home.watch.port}/"
    monkeypatch.setattr(type(home.watch), "on", False)
    assert not home.play(test) and (test.folder / "said").read_text() == "nowhere", "somebody has turned that off"


def test_without_networkmanager_apps_look_for_themselves(home, install):
    test = app(install, "import os; assert 'PI_HOME_NETWORK' not in os.environ")
    assert not home.play(test) and not home.net.now.ready


def test_a_new_version_of_pi_home_starts_it_again(home, shown):
    seen, answers = shown
    answers += [("renew", None), ("power", "poweroff")]
    home.run()
    assert len(seen) == 1 and len(answers) == 1 and not home.over.is_set()


def test_the_store_rests_while_an_app_is_on(home, install, monkeypatch):
    seen = []
    test = app(install, "")
    play = home._play
    monkeypatch.setattr(home, "_play", lambda app, going: seen.append(home.store.playing) or play(app, going))
    assert home.play(test) == "" and seen == [test.id] and not home.store.playing
    home.store.close()
    home.store.join(10)
    home.store._say(waiting=(test.id,))
    assert "wait" in home.play(test) and len(seen) == 1, "it would start with half of its files"


class Stage:
    """The home screen without a display. ``script`` is what happens in each frame."""

    leaving = panel = shop = tile = None
    pads = SimpleNamespace(idle=0.0)

    def __init__(self, apps, *_, store, **__):
        self.apps, self.store, self.result, self.said, self.started = apps, store, None, [], []

    def renew(self, apps):
        self.apps = apps

    def start(self, app):
        if not self.store.holds(app.id):
            self.started.append(app.id)

    def say(self, title, text):
        self.said.append(text)

    def close(self):
        pass


def test_what_happens_while_the_home_screen_is_there(home, install, monkeypatch):
    install("One")
    home.store.close()
    home.store.join(10)
    stages = []

    def frames(stage, ask):
        stages.append(stage)
        ask()
        assert [app.id for app in stage.apps] == ["one"] and not stage.started
        install("Two")
        home.store._say(changes=home.store.now.changes + 1)
        home.notice = "Please run this."
        ask()
        assert [app.id for app in stage.apps] == ["one", "two"] == [app.id for app in home.stage[1].apps] and stage.said == ["Please run this."]
        home.store._say(waiting=("two",), restart=True)
        home.wanted = stage.apps[1]
        ask()
        assert home.wanted is None and not stage.started and stage.result is None, "it waits until everything is done"
        home.store._say(waiting=())
        ask()
        assert stage.result == ("renew", None)
        home.store._say(restart=False)
        stage.result = None
        home._renewed("Please run that.")
        ask()
        assert stage.result is None and stage.said[-1] == "Please run that."
        home._renewed("")
        ask()
        return stage.result

    monkeypatch.setattr(main, "Screen", Stage)
    monkeypatch.setattr(main, "run", frames)
    assert home.show(apps.find(), "", "") == ("renew", None) and len(stages) == 1 and home.stage is None


def test_an_app_that_somebody_copies_or_removes_by_hand_is_noticed(home, install, monkeypatch):
    install("One")
    home.store.close()
    home.store.join(10)
    renewed = []

    def frames(stage, ask):
        def names():
            return [app.id for app in stage.apps]
        keep = stage.renew
        monkeypatch.setattr(stage, "renew", lambda found: (renewed.append(1), keep(found)))
        for _ in range(5):
            ask()
        assert names() == ["one"] and not renewed, "nothing has changed"
        two = install("Two")
        home.store._say(waiting=("one",))
        ask()
        assert names() == ["one"], "the store is still busy, and tells it itself"
        home.store._say(waiting=())
        ask()
        assert names() == ["one", "two"] == [app.id for app in home.stage[1].apps]
        (two / "pi-home.json").unlink()
        ask()
        assert names() == ["one"] and len(renewed) == 2
        stage.result = "end", None
        return stage.result

    monkeypatch.setattr(main, "SHELF", -1.0)
    monkeypatch.setattr(main, "Screen", Stage)
    monkeypatch.setattr(main, "run", frames)
    assert home.show(apps.find(), "", "") is None
