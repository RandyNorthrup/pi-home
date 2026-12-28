"""What apps do while nobody is here, with real processes. Only the clock and the sensors are made up."""

import json
import os
from pathlib import Path
import sys
import threading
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
        self.room, self.settings, self.night = tmp_path / "room", Settings(), time.mktime((2026, 12, 28, 2, 0, 0, 0, 0, -1)) - 1000
        self.begin()

    def begin(self):
        """Pi Home starts."""
        self.ends = []
        self.idle = idle.Idle(self.settings, self.supply, after=lambda: self.ends.append(self.idle.works), clock=lambda: self.now, date=lambda: self.night + self.now)

    def written(self):
        """What the card knows, as soon as all of it is there."""
        for thread in threading.enumerate():
            if thread.name == "work":
                thread.join()
        return Settings()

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
    world.written()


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
    assert world.idle.child is None and child.poll() is not None and time.monotonic() - began < 2 and world.ends == [False]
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


@pytest.mark.parametrize("end", ["heat", "busy", "off"])
def test_what_ends_it(world, install, end):
    work(install)
    world.heat = 59.0
    assert world.look()
    world.heat, child = 69.9, world.idle.child
    assert world.look(), "it may become warm"
    if end == "heat":
        world.heat = 70.0
    if end == "off":
        world.settings.change(idle="off")
    assert not world.look(busy=end == "busy") and child.poll() is not None


def test_a_charger_that_is_too_weak_gives_it_up_quietly(world, install):
    work(install)
    began, tries = world.now, []
    while world.now < began + 5 * 86400:
        if world.look():
            tries.append(round((world.now - began) / 3600, 1))
            world.supply.low = True
            world.idle.look(apps.find(), 700.0)     # in the very next frame
            assert not world.idle.works
            world.supply.low = False
            assert "The power supply is too weak for more. The next try is at " in world.idle.state()
        world.now += 300
    assert [round(hours) for hours in tries] == [0, 1, 3, 7, 15, 31, 55, 79, 103], "four times in a night, and at last once a day"


def test_after_half_an_hour_without_trouble_the_power_is_good_enough(world, install):
    work(install)
    for _ in range(2):
        assert world.look()
        world.now += 1900
        assert world.look()
        world.supply.low = True
        assert not world.look()
        world.supply.low = False
        world.now += 3500
        assert not world.look()
        world.now += 200
    assert world.look(), "one hour again, not two"


def test_a_raspberry_pi_that_goes_off_in_the_middle_does_not_do_so_again_and_again(world, install):
    work(install)
    assert world.look() and world.written().worked["on"]
    world.idle.child.kill()
    world.idle.child.wait()
    world.settings = world.written()       # the power is back
    world.begin()
    assert not world.written().worked["on"]
    world.now += 3500
    assert not world.look()
    world.now += 200
    assert world.look()
    world.idle.end()
    world.settings = world.written()
    world.begin()
    assert world.look(), "this time somebody has pressed something, which is no trouble"


def test_nothing_begins_while_somebody_else_holds_the_lock(world, install, monkeypatch):
    work(install)
    file, held = Path.home() / idle.LOCK, [True]

    def flock(lock, how):
        assert Path(lock.name) == file and how == 6
        if held:
            raise BlockingIOError
    monkeypatch.setattr(idle, "fcntl", SimpleNamespace(LOCK_EX=2, LOCK_NB=4, flock=flock))
    assert not world.look() and world.idle._lock is None
    held.clear()
    assert world.look()
    lock = world.idle._lock
    assert not lock.closed and not world.look(calm=0) and lock.closed


@pytest.mark.skipif(sys.platform == "win32", reason="locks of Linux")
def test_the_lock_is_a_real_one(world, install):
    import fcntl
    work(install)
    file = Path.home() / idle.LOCK
    file.parent.mkdir(parents=True)
    with file.open("a") as mine:
        fcntl.flock(mine, fcntl.LOCK_EX)
        assert not world.look()
    with file.open("a") as mine:
        assert world.look()
        with pytest.raises(BlockingIOError):
            fcntl.flock(mine, fcntl.LOCK_EX | fcntl.LOCK_NB)
        world.idle.end()
        fcntl.flock(mine, fcntl.LOCK_EX | fcntl.LOCK_NB)


def test_heat_ends_it_and_it_waits_for_ten_minutes(world, install):
    work(install)
    assert world.look()
    world.heat = 71.0
    assert not world.look()
    world.heat = 50.0
    assert not world.look()
    world.now += 600
    assert world.look()


def test_a_wrong_clock_does_not_stop_it_for_ever(world, install):
    work(install)
    world.settings.worked = {"until": world.night + 9e8, "weak": 2, "app": 7, "on": "yes"}
    world.begin()
    assert world.look()


def test_the_settings_say_what_it_does_and_has_done(world, install):
    code = """import time
print("made 1 cover", flush=True); print("made 34 covers\\n", flush=True); print("made 3", end="", flush=True); open("on", "w").write("x"); time.sleep(60)"""
    folder = work(install, name="Gallery", code=code)
    assert world.idle.state() == "Nothing has been done yet."
    assert world.look()
    assert world.idle.state() == "Gallery is working right now."
    wait_for(lambda: (folder / "on").exists() and (folder / "on").read_text())
    assert world.look() and world.idle.state() == "Gallery is working right now. It has made 34 covers."
    assert not world.look(calm=0)
    assert world.idle.state() == "Last night, Gallery made 34 covers."
    world.settings = world.written()
    world.begin()
    assert world.idle.state() == "Last night, Gallery made 34 covers.", "also after the power was off"
    world.now += 86400 * 3
    assert world.idle.state() == "On Monday, Gallery made 34 covers."


def test_somebody_who_ends_it_before_it_says_anything_still_reads_what_it_did_before(world, install):
    work(install)
    world.settings.worked = {"app": "Test", "said": "made 2 covers", "at": world.night}
    world.begin()
    assert world.look() and not world.look(calm=0) and world.idle.state().endswith("Test made 2 covers.")


@pytest.mark.parametrize("then, now, words", [
    ((27, 23), (28, 8), "Last night"), ((28, 3), (28, 8), "Last night"), ((28, 14), (28, 20), "Today"), ((27, 14), (28, 8), "Yesterday"), ((25, 23), (28, 8), "On Friday"), ((1, 3), (28, 8), "On December 1"),
])
def test_when_it_was_is_said_in_words(then, now, words):
    assert idle.day(*(time.mktime((2026, 12, *at, 0, 0, 0, 0, -1)) for at in (then, now))) == words


def test_programs_that_ask_are_told_that_there_is_no_sound_and_no_display(world, install, monkeypatch):
    monkeypatch.setenv("DISPLAY", ":0")
    monkeypatch.setenv("PULSE_SERVER", "somewhere")
    folder = work(install, code="import json, os; open('new', 'w').write(json.dumps(dict(os.environ))); os.rename('new', 'on')")
    file = folder / "pi-home.json"
    facts = json.loads(file.read_text())
    file.write_text(json.dumps({**facts, "environment": {"SDL_AUDIODRIVER": "alsa"}}))
    assert world.look()
    wait_for((folder / "on").exists)
    seen = json.loads((folder / "on").read_text())
    assert seen["SDL_AUDIODRIVER"] == seen["SDL_VIDEODRIVER"] == "dummy" and not {"DISPLAY", "PULSE_SERVER"} & set(seen)


@pytest.mark.skipif(sys.platform == "win32", reason="views of the system")
def test_it_has_no_sound_no_display_and_no_controller_even_if_it_tries(world, install):
    code = """import json, os, stat
def there(folder):
    return os.listdir(folder) if os.path.isdir(folder) else []
real = [f"/dev/{name}" for name in os.listdir("/dev") if name.startswith(("cec", "fb", "video", "media", "vchiq", "uinput", "hidraw")) and stat.S_ISCHR(os.stat(f"/dev/{name}").st_mode) and os.stat(f"/dev/{name}").st_rdev != os.stat("/dev/null").st_rdev]
open("new", "w").write(json.dumps([real, [there(folder) for folder in ("/dev/snd", "/dev/dri", "/dev/input", "/dev/bus", f"/run/user/{os.getuid()}")], os.getuid(), os.path.exists(os.environ["TMPDIR"])]))
os.rename("new", "on")"""
    before = [os.listdir(folder) for folder in ("/dev/snd", "/dev/dri", "/dev/input") if os.path.isdir(folder)]
    folder = work(install, code=code)
    assert world.look()
    wait_for((folder / "on").exists)
    assert json.loads((folder / "on").read_text()) == [[], [[], [], [], [], []], os.getuid(), True]
    assert (folder / "on").stat().st_uid == os.getuid()
    assert before == [os.listdir(folder) for folder in ("/dev/snd", "/dev/dri", "/dev/input") if os.path.isdir(folder)], "everybody else still has them"


REFUSED = "This system cannot keep such work away from the sound and the TV. So no app works."


@pytest.mark.skipif(sys.platform == "win32", reason="views of the system")
@pytest.mark.parametrize("limit, refused", [(0, True), (1, True), (100, False)])
def test_where_it_could_be_heard_it_does_not_run_at_all(world, install, monkeypatch, limit, refused):
    """A real refusal: the system allows only so many views, one below the other."""
    folder, hidden = work(install, code="open('on', 'w').close()"), idle.hidden
    monkeypatch.setattr(idle, "hidden", lambda command: ["unshare", "--user", "--map-current-user", "--keep-caps", "sh", "-c", f'echo {limit} > /proc/sys/user/max_user_namespaces && exec "$@"', "sh", *hidden(command)])
    assert world.look()
    world.idle.child.wait(20)
    assert not world.look() and (folder / "on").exists() != refused and (world.idle.state() == REFUSED) == refused
    assert not world.look(), "and not again before tomorrow"


UNSHARE = """#!/bin/sh
case "$*" in *--mount*) step=first ;; *) step=last ;; esac
[ "$REFUSED" != $step ] || { echo "unshare: write failed /proc/self/uid_map: Operation not permitted" >&2; exit 1; }
while [ "$1" != -- ]; do shift; done
shift; exec "$@"
"""


@pytest.mark.skipif(sys.platform == "win32", reason="a script of Linux")
@pytest.mark.parametrize("step", ["first", "folder", "device", "last", "none", "missing"])
def test_each_step_can_be_refused_whatever_this_computer_allows(world, install, monkeypatch, tmp_path, step):
    """With stand-ins for the programs that hide it. ``missing``: they do their part, but the command is not there."""
    code = "open('on', 'w').close(); print('made 2 covers')"
    folder = install("Test", idle=[str(tmp_path / "missing")]) if step == "missing" else work(install, code=code)
    (tmp_path / "bin").mkdir()
    (tmp_path / "device").touch()
    for name, script in ("unshare", UNSHARE), ("mount", '#!/bin/sh\ncase "$*" in *tmpfs*) step=folder ;; *) step=device ;; esac\n[ "$REFUSED" != $step ]\n'):
        (tmp_path / "bin" / name).write_text(script)
        (tmp_path / "bin" / name).chmod(0o755)
    monkeypatch.setenv("PATH", f"{tmp_path / 'bin'}:{os.environ['PATH']}")
    monkeypatch.setenv("REFUSED", step)
    monkeypatch.setattr(idle, "HIDE", idle.HIDE.replace("/dev/snd", str(tmp_path)).replace("/dev/cec*", str(tmp_path / "device")))      # so that there is something to hide
    assert world.look()
    world.idle.child.wait(20)
    assert not world.look() and (folder / "on").exists() == (step == "none") and not world.look()
    assert world.idle.state() == {"none": "Last night, Test made 2 covers.", "missing": "Nothing has been done yet."}.get(step, REFUSED)


def test_the_settings_say_if_the_system_refuses_to_hide_it(world, install, monkeypatch):
    folder = work(install, code="open('on', 'w').close(); print('made 2 covers')")
    monkeypatch.setattr(idle, "hidden", lambda command: [sys.executable, "-c", "raise SystemExit(1)"])
    assert world.look() and world.idle.state() == "Test is working right now."
    world.idle.child.wait(20)
    assert not world.look() and world.idle.state() == REFUSED and not (folder / "on").exists()
    monkeypatch.setattr(idle, "hidden", list)
    world.now += 86400
    assert world.look()
    world.idle.child.wait(20)
    assert not world.look() and world.idle.state().endswith("Test made 2 covers."), "as soon as it is allowed"


def test_whoever_presses_before_everything_is_hidden_has_not_seen_a_refusal(world, install, monkeypatch):
    work(install)
    monkeypatch.setattr(idle, "hidden", lambda command: [sys.executable, "-c", "import time; time.sleep(60)"])
    assert world.look() and not world.look(calm=0) and world.idle.state() == "Nothing has been done yet."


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
    monkeypatch.setattr(idle, "hidden", list)       # with what hides it, see test_each_step_can_be_refused_whatever_this_computer_allows
    assert not world.look() and not world.look() and not list(world.room.iterdir())
    assert world.idle.state() == "Nothing has been done yet.", "that is not a refusal of the system"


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
        leaving = panel = shop = result = tile = None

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
        with monkeypatch.context() as patch:
            patch.setattr(main.Ahead, "reading", True)
            ask()
            assert home.idle.child is None and not home.ahead.busy, "an app is being read from the card for its start"
        ask()
        children.append(home.idle.child)
        assert children[0].poll() is None
        assert home.ahead.busy, "and nothing is read while one of them works"
        home.ahead._done.add("one")
        wait_for(lambda: (folder / "on").exists() and (folder / "on").read_text())
        assert json.loads((folder / "on").read_text())[1] == str(home.files.place)
        return "start", stage.apps[0]

    monkeypatch.setattr(main, "Screen", Stage)
    monkeypatch.setattr(main, "run", frames)
    try:
        assert home.show(apps.find(), "", "")[0] == "start"
        assert home.idle.child is None and children[0].poll() is not None, "the app that comes has the Raspberry Pi for itself"
        assert not home.ahead._done, "the work may have pushed it out of the memory"
    finally:
        home.over.set()
        home.button.close()
        home.store.close()
        home.desk.close()
        home.watch.close()
