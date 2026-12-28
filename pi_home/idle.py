"""Lets the apps work while nobody uses the Raspberry Pi. Some have work that takes hours, such as making pictures of all games.

An app names a command for that (``idle`` in its manifest, see apps.py). It runs with the lowest priority, one app at a
time, when nobody has pressed anything for ten minutes, and only on a Raspberry Pi that is cool and has enough power,
memory and room on its card. A press, an app that is chosen, or heat ends it at once and without a warning, so the
command has to go on by itself the next time. When it has ended by itself, there is nothing left to do for a day.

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
import time

log = logging.getLogger(__name__)

QUIET = 600.0               # seconds without a press before anything begins
PACE = 2.0                  # seconds between two looks at the heat and the memory
DAY = 86400.0
COOL, HOT = 60.0, 70.0      # degrees: it begins below the first one and ends at the second one
MEMORY = 250 << 20          # bytes that have to be free when it begins
HEAT, PROC = Path("/sys/class/thermal/thermal_zone0/temp"), Path("/proc")
GENTLY = ("nice", "-n", "19", "ionice", "-c", "3") if os.name == "posix" else ()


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


class Idle:
    def __init__(self, settings, supply=None, *, clock=time.monotonic):
        self.settings, self.supply = settings, supply
        self.app, self.child = None, None       # the app that works right now, and its process
        self._clock, self._seen = clock, float("-inf")
        self._rested = {}       # {id: when its work ended by itself}
        self._room = None       # for what it writes for a moment

    def look(self, apps, calm, busy=False, files=""):
        """``calm``: seconds since the last press. ``busy``: Pi Home has something to do itself. ``files``: the folder that people fill."""
        now = self._clock()
        if self.child is not None:
            if calm < QUIET or busy or self.settings.idle != "on":
                self.end("somebody is here" if calm < QUIET else "Pi Home is busy" if busy else "nobody wants it")
            elif self.child.poll() is not None:
                self._rested[self.app.id] = now
                log.info("%s has done its work, with %s", self.app.name, self.child.returncode)
                self.end()
            elif now - self._seen >= PACE:
                self._seen = now
                if heat() >= HOT:
                    self.end("it is too hot")
                elif self._is_weak():
                    self.end("there is too little power")
            return
        if calm < QUIET or busy or self.settings.idle != "on" or now - self._seen < PACE:
            return
        self._seen = now
        app = next((app for app in apps if app.idle and now - self._rested.get(app.id, float("-inf")) >= DAY), None)
        if app is not None and not self._is_weak() and heat() < COOL and memory() >= MEMORY:
            self._begin(app, files)

    def _is_weak(self):
        return self.supply is not None and self.supply.low

    def _begin(self, app, files):
        log.info("%s works while nobody is here", app.name)
        try:
            self._room = tempfile.mkdtemp(prefix="idle-", dir=os.environ.get("RUNTIME_DIRECTORY"))
            environment = {**os.environ, **app.environment, "PI_HOME": "1", "PI_HOME_FILES": str(files), "TMPDIR": self._room}
            group = {"process_group": 0} if os.name == "posix" else {}
            self.child = subprocess.Popen([*GENTLY, *app.idle], cwd=app.folder, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, env=environment, **group)
            self.app = app
            with contextlib.suppress(OSError):      # if the memory runs out all the same, the system ends this one first and not Pi Home
                (PROC / str(self.child.pid) / "oom_score_adj").write_text("900")
        except (OSError, ValueError) as error:
            log.warning("%s cannot work: %s", app.name, error)
            self._rested[app.id] = self._clock()
            self.end()

    def end(self, why=""):
        """At once, with everything that it has started."""
        if self.child is not None:
            if why:
                log.info("%s stops its work: %s", self.app.name, why)
            if os.name == "posix":
                with contextlib.suppress(ProcessLookupError, PermissionError):
                    os.killpg(self.child.pid, signal.SIGKILL)
            else:
                self.child.kill()
            with contextlib.suppress(subprocess.TimeoutExpired):
                self.child.wait(2)
        if self._room is not None:
            shutil.rmtree(self._room, ignore_errors=True)
        self.app = self.child = self._room = None
