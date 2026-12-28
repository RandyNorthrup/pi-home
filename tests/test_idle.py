"""What apps do while nobody is here, with real processes. Only the clock and the sensors are made up."""

import json
from pathlib import Path
import sys
import time
from types import SimpleNamespace

import pytest

from pi_home import apps, idle, main
from pi_home.main import Home
from pi_home.settings import Settings

SLOW = """import json, os, pathlib, time
pathlib.Path(os.environ["TMPDIR"], "big").write_text("x")
pathlib.Path("on").write_text(json.dumps([os.environ[name] for name in ("TMPDIR", "PI_HOME_FILES", "COLOR")]))
time.sleep(60)"""


class World:
    def __init__(self, tmp_path, monkeypatch):
        self.now, self.heat, self.memory, self.supply = 1000.0, 50.0, 400 << 20, SimpleNamespace(low=False)
        monkeypatch.setattr(idle, "heat", lambda: self.heat)
        monkeypatch.setattr(idle, "memory", lambda: self.memory)
        monkeypatch.setenv("RUNTIME_DIRECTORY", str(tmp_path / "room"))
        (tmp_path / "room").mkdir()
        self.room, self.settings = tmp_path / "room", Settings()
        self.idle = idle.Idle(self.settings, self.supply, clock=lambda: self.now)

    def look(self, calm=700.0, **more):
        """One look, long enough after the last one."""
        self.now += 5
        self.idle.look(apps.find(), calm, files="/films", **more)
        return self.idle.child is not None


@pytest.fixture()
def world(tmp_path, monkeypatch):
    world = World(tmp_path, monkeypatch)
    yield world
    world.idle.end()


def work(install, name="Test", code=SLOW, **facts):
    return install(name, idle=[sys.executable, "-c", code], environment={"COLOR": "blue"}, **facts)


def wait_for(there, seconds=20):
    until = time.monotonic() + seconds
    while not there():
        assert time.monotonic() < until
        time.sleep(0.02)


def test_an_app_works_when_nobody_is_here_and_a_press_ends_it_at_once(world, install):
    folder = work(install)
    assert not world.look(calm=599)
    assert world.look(calm=600)
    child = world.idle.child
    wait_for(lambda: (folder / "on").exists() and (folder / "on").read_text())
    room, files, color = json.loads((folder / "on").read_text())
    assert Path(room).parent == world.room and (Path(room) / "big").exists() and files == "/films" and color == "blue"
    assert world.look(calm=5000) and world.idle.child is child, "it is not started twice"
    began = time.monotonic()
    world.idle.look(apps.find(), 0.0)       # in the very same frame
    assert world.idle.child is None and child.poll() is not None and time.monotonic() - began < 2
    assert not list(world.room.iterdir()), "nothing stays in the memory"
    assert not world.look(calm=30) and world.look(calm=600), "the next time it goes on"


@pytest.mark.parametrize("what, back", [
    ({"heat": 60.0}, {"heat": 59.9}), ({"memory": 100 << 20}, {"memory": 300 << 20}), ({"supply": SimpleNamespace(low=True)}, {"supply": SimpleNamespace(low=False)}),
])
def test_it_does_not_begin_on_a_raspberry_pi_that_has_no_strength_for_it(world, install, what, back):
    work(install)
    for facts, begins in (what, False), (back, True):
        for name, value in facts.items():
            setattr(world, name, value)
        world.idle.supply = world.supply
        assert world.look() == begins


def test_it_does_not_begin_while_pi_home_is_busy_or_nobody_wants_it(world, install):
    work(install)
    assert not world.look(busy=True)
    world.settings.change(idle="off")
    assert not world.look() and Settings().idle == "off"
    world.settings.change(idle="on")
    assert world.look()


@pytest.mark.parametrize("end", ["heat", "supply", "busy", "off"])
def test_what_ends_it(world, install, end):
    work(install)
    world.heat = 59.0
    assert world.look()
    world.heat, child = 69.9, world.idle.child
    assert world.look(), "it may become warm"
    if end == "heat":
        world.heat = 70.0
    world.supply.low = end == "supply"
    if end == "off":
        world.settings.change(idle="off")
    assert not world.look(busy=end == "busy") and child.poll() is not None


def test_when_its_work_is_done_it_rests_for_a_day_and_the_next_app_has_its_turn(world, install):
    work(install, "One", "open('one', 'a').write('x')")
    work(install, "Two", "raise SystemExit(3)")
    install("Three")
    turns = []
    for _ in range(4):
        if world.look():
            turns.append(world.idle.app.id)
            world.idle.child.wait(20)
            assert not world.look() and not list(world.room.iterdir())
    assert turns == ["one", "two"], "also after an error, so that it does not try the whole night"
    world.now += 86400
    assert world.look() and world.idle.app.id == "one"


def test_a_command_that_is_not_there_hurts_nobody(world, install, tmp_path, monkeypatch):
    install("Test", idle=[str(tmp_path / "missing")])
    monkeypatch.setattr(idle, "GENTLY", ())
    assert not world.look() and not world.look() and not list(world.room.iterdir())


def test_an_app_without_such_work_is_left_alone(world, install):
    install("Test")
    assert not world.look()


@pytest.mark.skipif(sys.platform == "win32", reason="groups of processes")
def test_everything_that_it_has_started_ends_with_it_and_it_is_gentle(world, install):
    folder = work(install, code="import os, subprocess, sys, time; helper = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)']); time.sleep(0.5); open('on', 'w').write(f'{helper.pid} {os.nice(0)} ' + open('/proc/self/oom_score_adj').read()); time.sleep(60)")
    assert world.look()
    wait_for(lambda: (folder / "on").exists() and (folder / "on").read_text())
    helper, nice, first = (folder / "on").read_text().split()
    assert int(nice) >= 19 and first == "900"
    world.idle.end()

    def is_gone():
        try:
            return Path(f"/proc/{helper}/stat").read_text().rsplit(")", 1)[1].split()[0] == "Z"
        except FileNotFoundError:
            return True
    wait_for(is_gone, 5)


@pytest.mark.parametrize("facts", [{"idle": "python3 work.py"}, {"idle": [1]}, {"idle": {"path": "x"}}, {"idle": ["a\0b"]}, {}])
def test_only_a_list_of_words_is_a_command(install, facts):
    install("Test", **facts)
    assert [app.idle for app in apps.find()] == [()], "the app is there all the same"


def test_heat_and_memory_are_read_from_the_system(tmp_path, monkeypatch):
    monkeypatch.setattr(idle, "HEAT", tmp_path / "temp")
    monkeypatch.setattr(idle, "PROC", tmp_path)
    assert idle.heat() == 0 and idle.memory() > 1 << 35, "a computer that does not tell"
    (tmp_path / "temp").write_text("58534\n")
    (tmp_path / "meminfo").write_text("MemTotal:         943000 kB\nMemFree:           50000 kB\nMemAvailable:     512000 kB\n")
    assert idle.heat() == 58.534 and idle.memory() == 512000 << 10


def test_the_home_screen_lets_them_work_until_somebody_chooses_something(install, monkeypatch, tmp_path):
    folder = work(install)
    monkeypatch.setattr(idle, "heat", lambda: 50.0)
    monkeypatch.setattr(idle, "memory", lambda: 1 << 40)
    home, children = Home(Settings(), port=0, hidden=True), []

    class Stage:
        leaving = panel = shop = result = None

        def __init__(self, found, *_, **__):
            self.apps, self.pads = found, SimpleNamespace(idle=0.0)

        def close(self):
            pass

    def frames(stage, ask):
        ask()
        assert home.idle.child is None
        stage.pads.idle = 601.0
        monkeypatch.setattr(home.files, "coming", lambda: ("film.mp4", 0.5))
        ask()
        assert home.idle.child is None, "somebody sends a file"
        monkeypatch.setattr(home.files, "coming", lambda: None)
        ask()
        children.append(home.idle.child)
        assert children[0].poll() is None
        wait_for(lambda: (folder / "on").exists() and (folder / "on").read_text())
        assert json.loads((folder / "on").read_text())[1] == str(home.files.place)
        return "start", stage.apps[0]

    monkeypatch.setattr(main, "Screen", Stage)
    monkeypatch.setattr(main, "run", frames)
    try:
        assert home.show(apps.find(), "", "")[0] == "start"
        assert home.idle.child is None and children[0].poll() is not None, "the app that comes has the Raspberry Pi for itself"
    finally:
        home.over.set()
        home.button.close()
        home.store.close()
        home.desk.close()
        home.watch.close()
