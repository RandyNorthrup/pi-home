"""Lets the apps work while nobody uses the Raspberry Pi. Some have work that takes hours, such as making pictures of all games.

An app names a command for that (``idle`` in its manifest, see apps.py). It runs with the lowest priority, one app at a
time, when nobody has pressed anything for ten minutes, and only on a Raspberry Pi that is cool and has enough power,
memory and room on its card. A press, an app that is chosen, or heat ends it at once and without a warning, so the
command has to go on by itself the next time. When it has ended by itself, there is nothing left to do for a day.

Nobody notices it. On Linux it gets a view of the system in which there is no sound, no display, no camera and no
controller, so it cannot make a sound or wake the TV, even if it tries. If the system does not allow that, it does not
run, and the settings say so. And it does not count as a press, so the screen saver and the black display after it come
as always.

A charger that is too weak gives it up quietly: after the first time without enough power it waits for an hour, then
for two, four, eight, and at last for a day. That makes four tries in a night at most, and one in a day later on. The
same counts if the Raspberry Pi went off in the middle, so it cannot do so again and again.

Whoever needs the Raspberry Pi for hours, such as for a measurement, holds the lock LOCK. Then nothing begins here. Pi
Home holds it itself while an app works.

There is no thread for this: the home screen calls ``look`` for each frame. While an app is on there are no frames,
and nothing works then.
"""

import contextlib
import logging
import os
from pathlib import Path
import shutil
import signal
import subprocess
import tempfile
import threading
import time

from .apps import text

try:
    import fcntl
except ImportError:             # Windows
    fcntl = None

log = logging.getLogger(__name__)

QUIET = 600.0               # seconds without a press before anything begins, and those after heat has ended it
PACE = 2.0                  # seconds between two looks at the heat and the memory
HOUR, DAY = 3600.0, 86400.0
ENOUGH = 1800.0             # seconds of work after which the power is good enough after all
COOL, HOT = 60.0, 70.0      # degrees: it begins below the first one and ends at the second one
MEMORY = 250 << 20          # bytes that have to be free when it begins
LONGEST = 60                # letters of what an app says about its work
HEAT, PROC = Path("/sys/class/thermal/thermal_zone0/temp"), Path("/proc")
LOCK = ".cache/pi-home/work.lock"       # in the home folder
GENTLY = ("nice", "-n", "19", "ionice", "-c", "3") if os.name == "posix" else ()
# $1: the folder with the ways to the sound. $2, $3: the numbers of the user and the group, who has to be somebody else for the first lines.
# The empty line at the end says that everything is hidden. Without it the system has refused something, and the command has not run.
HIDE = """for place in /dev/snd /dev/dri /dev/input /dev/bus "$1"; do [ ! -d "$place" ] || mount -t tmpfs none "$place" || exit; done
for place in /dev/cec* /dev/fb* /dev/video* /dev/media* /dev/vchiq /dev/uinput /dev/hidraw*; do [ ! -e "$place" ] || mount --bind /dev/null "$place" || exit; done
user=$2 group=$3; shift 3; exec unshare --user --map-user="$user" --map-group="$group" -- sh -c 'echo; exec "$@"' sh "$@\""""
SILENT = {"SDL_AUDIODRIVER": "dummy", "SDL_VIDEODRIVER": "dummy"}       # so that programs do not look for what is not there
LOUD = "DISPLAY", "WAYLAND_DISPLAY", "PI_HOME_DISPLAY", "PULSE_SERVER", "PIPEWIRE_REMOTE"


def heat():
    """Degrees of the processor, or 0 if nobody can tell."""
    try:
        return int(HEAT.read_text()) / 1000
    except (OSError, ValueError):
        return 0.0


def memory():
    """Bytes that programs can still have, or a lot if nobody can tell."""
    try:
        return next(int(line.split()[1]) << 10 for line in (PROC / "meminfo").read_text().splitlines() if line.startswith("MemAvailable:"))
    except (OSError, StopIteration, ValueError):
        return 1 << 40


def hidden(command):
    """The command line with which it cannot be heard or seen."""
    if os.name != "posix":
        return [*command]
    user = os.getuid()
    return ["unshare", "--user", "--map-root-user", "--mount", "--", "sh", "-c", HIDE, "sh", f"/run/user/{user}", str(user), str(os.getgid()), *command]


def day(then, now):
    """When something was, for the beginning of a sentence."""
    was, today = time.localtime(then), time.localtime(now)
    ago = round((time.mktime((*today[:3], 12, 0, 0, 0, 0, -1)) - time.mktime((*was[:3], 12, 0, 0, 0, 0, -1))) / DAY)
    if ago == 0 and was.tm_hour < 9 or ago == 1 and was.tm_hour >= 21:
        return "Last night"
    return {0: "Today", 1: "Yesterday"}.get(ago) or (f"On {time.strftime('%A', was)}" if 0 < ago < 7 else f"On {time.strftime('%B', was)} {was.tm_mday}")


class Idle:
    def __init__(self, settings, supply=None, *, after=lambda: None, clock=time.monotonic, date=time.time):
        """``after`` is called when a work has ended, no matter how. It may have pushed out of the memory what others had read."""
        self.settings, self.supply, self.after = settings, supply, after
        self.app, self.child = None, None       # the app that works right now, and its process
        self.refused = False    # the system does not let anything work unnoticed
        self._clock, self._date, self._seen, self._since = clock, date, float("-inf"), 0.0
        self._rested = {}       # {id: when its work ended by itself}
        self._cooling = float("-inf")           # when heat has ended it
        self._room, self._said, self._rest, self._lock = None, "", b"", None        # room: for what it writes for a moment
        self._runs = False      # the command itself, and not only what hides it
        self._work = {"app": "", "said": "", "at": 0.0, "on": False, "weak": 0, "until": 0.0}      # what the card keeps
        for name, value in settings.worked.items():
            if type(value) is type(self._work.get(name)):
                self._work[name] = value
        if self._work["on"]:
            log.info("the Raspberry Pi went off while %s was working", self._work["app"])
            self._give_up()
            self._note(on=False)

    @property
    def works(self):
        return self.child is not None

    @property
    def paused(self):
        """Until when it waits for a better power supply, or 0."""
        until = self._work["until"]
        return until if self._date() < until <= self._date() + DAY else 0.0         # the clock may have been wrong

    def look(self, apps, calm, busy=False, files=""):
        """``calm``: seconds since the last press. ``busy``: Pi Home has something to do itself. ``files``: the folder that people fill."""
        now = self._clock()
        if self.child is not None:
            if calm < QUIET or busy or self.settings.idle != "on":
                self.end("somebody is here" if calm < QUIET else "Pi Home is busy" if busy else "nobody wants it")
            elif self.supply is not None and self.supply.low:
                self._give_up()
                self.end("there is too little power")
            elif self.child.poll() is not None:
                self._rested[self.app.id] = now
                log.info("%s has done its work, with %s", self.app.name, self.child.returncode)
                self.end()
            elif now - self._seen >= PACE:
                self._seen = now
                self._hear()
                if self._work["weak"] and now - self._since >= ENOUGH:
                    self._work["weak"] = 0
                if heat() >= HOT:
                    self._cooling = now
                    self.end("it is too hot")
            return
        if calm < QUIET or busy or self.settings.idle != "on" or now - self._seen < PACE:
            return
        self._seen = now
        app = next((app for app in apps if app.idle and now - self._rested.get(app.id, float("-inf")) >= DAY), None)
        if app is None or self.paused or now - self._cooling < QUIET or self.supply is not None and self.supply.low:
            return
        if heat() < COOL and memory() >= MEMORY and self._take():
            self._begin(app, files)

    def _take(self):
        """Get the lock, unless somebody else has it."""
        if fcntl is None:
            return True
        try:
            file = Path.home() / LOCK
            file.parent.mkdir(parents=True, exist_ok=True)
            self._lock = file.open("a")
            fcntl.flock(self._lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return True
        except OSError:
            self._leave()
            return False

    def _leave(self):
        if self._lock is not None:
            self._lock.close()
            self._lock = None

    def _give_up(self):
        """There was not enough power. Each time it waits twice as long."""
        pause = min(DAY, HOUR * 2 ** min(self._work["weak"], 5))
        self._work.update(weak=self._work["weak"] + 1, until=self._date() + pause)
        log.info("the power supply is too weak for work, the next try is in %d hours", pause / HOUR)

    def _note(self, **facts):
        """Write it down. The card may take its time, and somebody may have just pressed a button."""
        self._work.update(facts)
        threading.Thread(target=self.settings.change, kwargs={"worked": dict(self._work)}, name="work").start()

    def _begin(self, app, files):
        log.info("%s works while nobody is here", app.name)
        try:
            self._room = tempfile.mkdtemp(prefix="idle-", dir=os.environ.get("RUNTIME_DIRECTORY"))
            environment = {**{name: value for name, value in os.environ.items() if name not in LOUD}, **app.environment, "PI_HOME": "1", "PI_HOME_FILES": str(files), "TMPDIR": self._room, **SILENT}
            group = {"process_group": 0} if os.name == "posix" else {}
            command = hidden(app.idle)
            self._runs = command == [*app.idle]
            self.child = subprocess.Popen([*GENTLY, *command], cwd=app.folder, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, bufsize=0, env=environment, **group)
            os.set_blocking(self.child.stdout.fileno(), False)
            self.app, self._since, self._said, self._rest = app, self._clock(), "", b""
            self._note(on=True, app=app.name)
            with contextlib.suppress(OSError):      # if the memory runs out all the same, the system ends this one first and not Pi Home
                (PROC / str(self.child.pid) / "oom_score_adj").write_text("900")
        except (OSError, ValueError) as error:
            log.warning("%s cannot work: %s", app.name, error)
            self._rested[app.id] = self._clock()
            self.end()

    def _hear(self):
        """The last line that it has written says what it has done."""
        with contextlib.suppress(OSError):
            while new := self.child.stdout.read(65536):
                self._runs, self.refused = True, False
                *lines, self._rest = (self._rest + new).split(b"\n")
                self._rest = self._rest[-1000:]
                self._said = next((said for line in reversed(lines) if (said := text(line.decode("utf-8", "replace"), LONGEST))), self._said)

    def end(self, why=""):
        """At once, with everything that it has started."""
        if self.child is not None:
            by_itself = self.child.poll() is not None
            if why:
                log.info("%s stops its work: %s", self.app.name, why)
            if os.name == "posix":
                with contextlib.suppress(ProcessLookupError, PermissionError):
                    os.killpg(self.child.pid, signal.SIGKILL)
            else:
                self.child.kill()
            with contextlib.suppress(subprocess.TimeoutExpired):
                self.child.wait(2)
            self._hear()
            if by_itself and not self._runs:
                self.refused = True
                log.warning("the system does not let %s work without a display and sound, so it does not work at all", self.app.name)
            self.child.stdout.close()
            self._note(on=False, **({"said": self._said, "at": self._date()} if self._said else {}))
        if self._room is not None:
            shutil.rmtree(self._room, ignore_errors=True)
        self._leave()
        worked, self.app, self.child, self._room = self.child is not None, None, None, None
        if worked:
            self.after()

    # -- in words -----------------------------------------------------------------------------
    def state(self):
        """What it does now or has done last, in a sentence or two."""
        work = self._work
        if self.refused:
            return "This system cannot keep such work away from the sound and the TV. So no app works."
        if self.child is not None:
            return f"{self.app.name} is working right now." + (f" It has {self._said}." if self._said else "")
        done = f"{day(work['at'], self._date())}, {work['app']} {work['said']}." if work["said"] else "Nothing has been done yet."
        if self.paused and self.settings.idle == "on":
            done += f" The power supply is too weak for more. The next try is at {time.strftime('%I:%M %p', time.localtime(self.paused)).lstrip('0')}."
        return done
