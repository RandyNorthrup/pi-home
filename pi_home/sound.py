"""Where the sound comes out, and how loud it is.

PipeWire mixes the sound of all programs and gives it to one of the outputs: the audio
jack, a TV at HDMI, something at USB, or headphones with Bluetooth. An app only plays to "default" and does not have
to know about any of this. ``pw-dump`` tells what there is, and tells again when something
changes. It costs nothing in between.

Until somebody chooses an output, the sound is at the TV, whatever else is plugged in. Only
if no display takes any sound, it is at the jack, and people are told so.

What somebody has chosen stays, for good. While it is not there, the TV fills in, and as soon
as it is there again, the sound goes back to it.

Headphones and speakers with Bluetooth go before all of that, also before what somebody
has chosen: whoever switches them on wants to hear something there. When they go off, the
sound is where it was before. It stays there while somebody chooses another output, until
they are switched on again.
"""

from dataclasses import dataclass, replace
import functools
import json
import logging
import math
import os
from pathlib import Path
import queue
import re
import shutil
import socket
import subprocess
import threading
import time

import numpy as np

from . import presence

log = logging.getLogger(__name__)

BOTH = "pi_home_both"   # an output that plays through the TV and the jack at the same time, see sound.sh
JOINT = Path("/etc/systemd/user/pi-home-both.service")      # what makes it. It only runs while somebody uses that output, because it costs all apps something
NAMES = {"jack": "Audio jack", "hdmi": "TV or monitor (HDMI)", "both": "TV and audio jack together"}
ORDER = "hdmi", "jack", "both", "usb", "bluetooth", "board"
STEP = 5                # percent for each press
RETRY = 3.0             # seconds until PipeWire is looked for again
LOOK = 5.0              # seconds between two looks at the display
SURE = 0.5              # seconds after a change until PipeWire is asked where the sound is
TRUST = 1.0             # seconds in which a level counts that has been asked for but not confirmed
GENTLE = 40             # percent for headphones that have never been here. They are close to an ear
FIRST = 3.0             # seconds in which they may not be louder. They tell their own level a moment after they have come
MANY = 20               # so many headphones are remembered
RATE, HALF = 48_000, 24_000     # the second one is enough for the test sound, and takes half the time to make
NEAR = re.compile(r"bluez_output\.((?:[0-9A-F]{2}_){5}[0-9A-F]{2})", re.IGNORECASE)
ALONE = {**os.environ, "DISABLE_RTKIT": "1"}         # or else each short program asks a service whether it may be more important than others, and has to wait for the answer before it can end. If that never comes, nothing happens for 8 seconds
RAW = "--channels", "2", "--format", "s16", "--raw"


@dataclass(frozen=True)
class Output:
    node: str               # its name for PipeWire, which stays the same
    number: int             # and this one does not
    kind: str               # "jack", "hdmi", "both", "usb", "bluetooth" or "board", for a sound card on top of the Raspberry Pi
    name: str
    level: int = 0          # percent
    muted: bool = False
    records: bool = False   # whether it has a microphone or a line input as well
    parts: tuple = ()       # the numbers of what has a volume. PipeWire remembers it for real outputs only


@dataclass(frozen=True)
class Now:
    outputs: tuple = ()
    on: str = ""            # the node that is in use

    @property
    def current(self):
        return next((output for output in self.outputs if output.node == self.on), None)


def _kind(node, words, device):
    if node == BOTH:
        return "both"
    if "hdmi" in node:
        return "hdmi"
    if node.startswith("bluez"):
        return "bluetooth"
    if device.get("device.bus") == "usb":
        return "usb"
    return "jack" if "bcm2835" in f"{words.get('node.nick')} {words.get('alsa.card_name')}" else "board"


def _loudness(node, device):
    """{"channelVolumes": …, "mute": …} of an output.

    A sound card knows both by itself, in its route. What its node says is only right while something plays: until then
    that is always the full volume, and never muted.
    """
    def told(thing, what):
        return ((thing.get("info") or {}).get("params") or {}).get(what) or ()

    port = node["info"]["props"].get("card.profile.device")
    routes = (route.get("props") or {} for route in told(device, "Route") if route.get("direction") == "Output" and route.get("device") == port)
    return next((state for state in (*routes, *told(node, "Props")) if state.get("channelVolumes")), {})


def read(things, joint=False):
    """What pw-dump tells, as {number: thing}, in the words of this program. ``joint``: whether ``BOTH`` can be made, so that people can choose it."""
    def words(thing):
        return (thing.get("info") or {}).get("props") or {}

    records = {words(thing).get("device.id") for thing in things.values() if words(thing).get("media.class") == "Audio/Source"}
    found, on = [], ""
    for number, thing in sorted(things.items()):
        if thing.get("type", "").endswith(":Metadata") and (thing.get("props") or {}).get("metadata.name") == "default":
            on = next((entry["value"].get("name", "") for entry in thing.get("metadata", ()) if entry.get("key") == "default.audio.sink" and isinstance(entry.get("value"), dict)), on)
        about = words(thing)
        node = about.get("node.name", "")
        if about.get("media.class") != "Audio/Sink" or node == "auto_null":     # that one is there when nothing else is
            continue
        card = things.get(about.get("device.id"), {})
        kind, state = _kind(node, about, words(card)), _loudness(thing, card)
        name = NAMES.get(kind) or about.get("node.nick") or about.get("node.description") or node
        # People hear a third of the numbers. All programs with PipeWire show it like this.
        level = round(100 * max(state.get("channelVolumes", (0,))) ** (1 / 3))
        found.append(Output(node, number, kind, name, level, bool(state.get("mute")), kind == "usb" and about.get("device.id") in records, (number,)))
    if joint and not any(output.kind == "both" for output in found):
        found.append(Output(BOTH, 0, "both", NAMES["both"]))
    found = [_together(output, found) if output.kind == "both" else output for output in found]
    found = sorted((output for output in found if output is not None), key=lambda output: ORDER.index(output.kind))
    names = [output.name for output in found]
    found = [replace(output, name=f"{output.name} {names[:place + 1].count(output.name)}") if names.count(output.name) > 1 else output for place, output in enumerate(found)]
    return Now(tuple(found), on)


def _merged(old, new):
    """All of a list of settings is told only once. After that comes only what has changed."""
    if not new["type"].endswith(":Metadata"):
        return new
    entries = {(entry.get("subject"), entry.get("key")): entry for entry in (*old.get("metadata", ()), *new.get("metadata", ()))}
    return {**old, **new, "metadata": [entry for entry in entries.values() if entry.get("value") is not None]}


def _together(both, found):
    """It is as loud as its parts. Without all of them there is no use for it."""
    parts = [output for output in found if output.kind in ("hdmi", "jack")]
    if len({part.kind for part in parts}) < 2:
        return None
    return replace(both, level=max(part.level for part in parts), muted=all(part.muted for part in parts), parts=tuple(part.number for part in parts))


def best(outputs, speakers):
    """Where the sound is until somebody chooses, or None. ``speakers``: whether the display has any."""
    order = "bluetooth", *(("hdmi",) if speakers else ()), "jack", "board", "usb", "hdmi", "both"
    return min(outputs, key=lambda output: (order.index(output.kind), output.records), default=None)       # a recorder or a webcam is there for something else


def chime():
    """A tone at the left and then a higher one at the right, as raw sound."""
    def tone(start, pitch):
        t = np.arange(int(RATE * 1.6)) / RATE - start
        return np.where(t < 0, 0, np.clip(t * 200, 0, 1) * np.exp(-5 * np.maximum(t, 0)) * (np.sin(2 * np.pi * pitch * t) + 0.3 * np.sin(4 * np.pi * pitch * t)))
    return (np.stack([tone(0, 523.25), tone(0.6, 783.99)], 1) * 11_000).astype("<i2").tobytes()


def sample():
    """Something to judge headphones or speakers by, as raw sound: a tone at the left, one at the right, one on both sides, and then some music.

    It begins with a little silence, because headphones with Bluetooth need a moment until they play.
    """
    sound = np.zeros((2, int(HALF * 9.6)), np.float32)

    @functools.cache
    def note(pitch, fades, length):
        t = np.arange(int(HALF * length), dtype=np.float32) / HALF
        wave = np.sin(2 * math.pi * pitch * t)
        wave += 0.35 * np.sin(4 * math.pi * pitch * t)
        return wave * np.minimum(t * 200, 1) * np.minimum((length - t) * 50, 1) * np.exp(-fades * t)

    def play(start, pitch, loud=1.0, side=0.5, fades=5.0, length=1.4):
        wave, begin = note(pitch, fades, length), int(HALF * start)
        for ear, share in enumerate((math.cos(side * math.pi / 2), math.sin(side * math.pi / 2) if side else 0.0)):
            if share > 0.001:
                sound[ear, begin:begin + len(wave)] += loud * share * wave

    play(0.4, 523.25, side=0.0)
    play(1.4, 523.25, side=1.0)
    play(2.4, 783.99)
    for bar, (bass, *chord) in enumerate(((130.81, 261.63, 329.63, 392.0), (98.0, 246.94, 293.66, 392.0), (110.0, 261.63, 329.63, 440.0), (87.31, 261.63, 349.23, 440.0))):
        start = 3.6 + bar * 1.2
        play(start, bass, 0.8, fades=2.0)
        for number in range(8):     # up and down again, from the left to the right
            step = (0, 1, 2, 3, 2, 1, 2, 3)[number]
            play(start + number * 0.15, 2 * (chord[step] if step < 3 else 2 * chord[0]), 0.35, 0.15 + 0.7 * number / 7, 6.0, 0.8)
    for pitch in 65.41, 261.63, 329.63, 392.0:
        play(8.4, pitch, 0.45, fades=3.0, length=1.2)
    return (sound * (11_000 / float(np.abs(sound).max()))).astype("<i2").T.tobytes()


class Sound(threading.Thread):
    """``now`` says how things are. What people ask for is done by a second thread, so nobody has to wait."""

    def __init__(self, settings, speakers=presence.speakers):
        super().__init__(daemon=True, name="sound")
        self.settings, self.now, self.note = settings, Now(), ""        # note: what a button has done, for the display
        self.news, self._told = None, ""        # news: a new ``line`` that the display has not shown yet
        self._speakers, self._heard, self._last = speakers, speakers(), True    # heard: what the display says about its speakers. last: what it said at the last look
        self._things, self._jobs, self._over, self._listener = {}, queue.SimpleQueue(), threading.Event(), None
        self._aim = None        # (node, level, muted, since when) that has been asked for
        self._asked = 0.0       # when PipeWire was last told which output to use
        self._check, self._lock = math.inf, threading.Lock()    # when to ask that, and only one thread at a time changes what is known
        self._near, self._guests = (), []       # the outputs with Bluetooth, and those of them that the sound goes to, the last one first
        self._new = {}          # {output with Bluetooth that has never been here: until when it may not be loud}
        self._joint = JOINT.is_file()
        self._stuck, self._woke = set(), 0.0    # the numbers of outputs that have refused the sound and have not played since, and when one of them last got it once more
        self._worker = threading.Thread(target=self._work, daemon=True, name="sound work")
        self._test = None       # the thread that plays the test sound

    @property
    def there(self):
        return bool(self.now.outputs)

    # -- what PipeWire tells ------------------------------------------------------------------
    def run(self):
        if shutil.which("pw-dump") is None:
            log.info("there is no PipeWire, so the sound stays as it is")
            return
        self._worker.start()
        while not self._over.is_set():
            try:
                with subprocess.Popen(["pw-dump", "--monitor", "--no-colors"], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, encoding="utf-8", errors="replace") as self._listener:  # noqa: S607
                    self._listen(self._listener.stdout)
            except OSError as error:
                log.warning("cannot listen to PipeWire: %s", error)
            self._things, self._stuck, self.now = {}, set(), Now()
            self._over.wait(RETRY)

    def _listen(self, lines):
        """Each change is a list, and its end is alone on a line."""
        parts = []
        for line in lines:
            parts.append(line)
            if line.rstrip() == "]":
                try:
                    self._take(json.loads("".join(parts)))
                except (ValueError, TypeError, KeyError, AttributeError) as error:
                    log.warning("PipeWire says something strange: %s", error)
                parts = []

    def _take(self, changes):
        with self._lock:
            self._understand(changes)

    def _understand(self, changes):
        for thing in changes:
            if thing.get("info", True) is None:     # it is gone
                self._things.pop(thing["id"], None)
                self._stuck.discard(thing["id"])
            elif not thing.get("type", "").endswith((":Node", ":Device", ":Metadata")):
                continue
            else:
                self._things[thing["id"]] = _merged(self._things.get(thing["id"], {}), thing)
                self._notice(thing)
        before, self.now = self.now, read(self._things, self._joint)
        if [output.node for output in before.outputs] != [output.node for output in self.now.outputs]:
            log.info("sound can come out of: %s", ", ".join(output.name for output in self.now.outputs) or "nothing")
            self._asked = 0.0
            self._check = time.monotonic() + SURE
        self._greet()
        self._settle()
        self._wake()

    def _notice(self, thing):
        """An output may refuse the sound for a moment, for example while the display changes its picture."""
        state = (thing.get("info") or {}).get("state")
        if state == "error":
            self._stuck.add(thing["id"])
        elif state == "running":
            self._stuck.discard(thing["id"])

    def _wake(self):
        """After an output has refused once, PipeWire never tries it again, and whatever plays there waits for good: a game
        stands still. It does try when somebody new comes. So this listens there for a moment (tried with 1.4.2: the
        commands for a node, Start and Suspend, do not help)."""
        on, now = self.now.current, time.monotonic()
        for number in on.parts if on is not None and now - self._woke > RETRY else ():
            thing = self._things.get(number) or {}
            if number in self._stuck and (thing.get("info") or {}).get("state") == "suspended":      # first it says "error" for some seconds
                log.info("%s has refused the sound, and gets it once more", on.name)
                self._woke = now
                self._jobs.put(lambda node=thing["info"]["props"]["node.name"]: self._tell("timeout", "0.5", "pw-record", "--target", node, "-P", "{ stream.capture.sink = true }", os.devnull, check=False))     # it has to be ended, and then it always says that it has failed

    def _ask(self):
        """Where the sound comes out, right now.

        While any program connects to PipeWire's settings, PipeWire tells their changes to that one alone, and pw-dump
        never hears of them (seen with 1.4.2). When headphones go off, all of that happens at once.
        """
        try:
            told = subprocess.run(["pw-metadata", "-n", "default", "0", "default.audio.sink"], env=ALONE, stdin=subprocess.DEVNULL, capture_output=True, encoding="utf-8", errors="replace", timeout=8, check=False).stdout  # noqa: S607
            return json.loads(re.search(r"key:'default\.audio\.sink' value:'(\{.*?\})'", told)[1])["name"]
        except (OSError, subprocess.SubprocessError, ValueError, TypeError, KeyError) as error:
            log.debug("PipeWire does not tell where the sound is: %r", error)
            return ""

    def _make_sure(self):
        node = self._ask()
        with self._lock:
            place = next((thing for thing in self._things.values() if (thing.get("props") or {}).get("metadata.name") == "default"), None)
            if node and node != self.now.on and place is not None:
                log.info("nobody has told that the sound is somewhere else")
                old = next((entry for entry in place.get("metadata", ()) if entry.get("key") == "default.audio.sink"), {"subject": 0, "key": "default.audio.sink"})
                self._understand([{**place, "metadata": [{**old, "value": {"name": node}}]}])

    def _greet(self):
        """Headphones come and go."""
        there, now = {output.node: output for output in self.now.outputs if output.kind == "bluetooth"}, time.monotonic()
        came, self._near = [node for node in there if node not in self._near], tuple(there)
        self._guests = came + [node for node in self._guests if node in there]
        for node in came:
            if node not in self.settings.met:
                self.settings.change(met=[*self.settings.met, node][-MANY:])
                self._new[node] = now + FIRST
                self._soften(there[node])
                self._jobs.put(lambda node=node: self._play(chime, node))       # so that people hear that it has worked
        for node, until in list(self._new.items()):
            if now > until or node not in there or self._aim is not None and self._aim[0] == node:      # or somebody has changed it
                del self._new[node]
            elif there[node].level > GENTLE and node not in came:
                self._soften(there[node])

    def _soften(self, output):
        self._jobs.put(("wpctl", "set-volume", str(output.number), f"{GENTLE / 100:.2f}"))

    # -- which output -------------------------------------------------------------------------
    @property
    def chosen(self):
        """The one that somebody has chosen, as long as it is there. Headphones are chosen by switching them on. None: this program chooses.

        Without any display, the output of HDMI is only there by name: Linux refuses to play there, so nobody would hear anything.
        """
        there = {output.node: output for output in self.now.outputs if output.kind != "hdmi" or self._heard is not None}
        return next((there[node] for node in (*self._guests, self.settings.sound) if node in there), None)

    @property
    def wanted(self):
        return self.chosen or best(self.now.outputs, self._heard)

    @property
    def line(self):
        """What people have to know if the display takes no sound, or nothing."""
        wanted = self.wanted
        if self._heard or wanted is None or wanted.kind == "bluetooth" or wanted.kind != "hdmi" and self.chosen is not None:
            return ""
        why = "This display takes no sound." if self._heard is False else "The display does not say that it takes sound."
        return f"{why} {'Choose another output' if wanted.kind == 'hdmi' else f'It comes out of: {wanted.name}'}"

    def _look(self):
        """A display may have come or gone. While it changes its picture, it says nothing for a moment. So that only counts the second time."""
        heard = self._speakers()
        sure, self._last = heard or heard == self._last, heard
        if heard != self._heard and sure:
            self._heard, self._asked = heard, 0.0
        self._settle()
        self._wake()

    def _settle(self):
        wanted, now, line = self.wanted, time.monotonic(), self.line
        if line != self._told:
            self.news = self._told = line
        if wanted is not None and wanted.node != self.now.on and now - self._asked > RETRY:
            self._asked, self._check = now, now + SURE
            log.info("the sound comes out of: %s", wanted.name)
            self._jobs.put(self._point)
        elif wanted is not None and wanted.node != BOTH and self._joint and self._is_joined() and now - self._asked > RETRY:
            self._asked = now
            self._jobs.put(self._part)

    def _point(self):
        """Tell PipeWire which output it is. Somebody may have chosen another one while other things were done, so only the newest counts."""
        wanted = self.wanted
        if wanted is not None:
            if wanted.node == BOTH and self._joint:
                self._tell("systemctl", "--user", "start", JOINT.name)
            self._tell("pw-metadata", "-n", "default", "0", "default.configured.audio.sink", json.dumps({"name": wanted.node}))

    def _is_joined(self):
        """Whether ``BOTH`` is really there, and not only something that people can choose."""
        return any(((thing.get("info") or {}).get("props") or {}).get("node.name") == BOTH for thing in list(self._things.values()))

    def _part(self):
        """Nothing plays at ``BOTH`` any more. As long as it is there, PipeWire runs the jack and the TV in step, whoever plays."""
        wanted = self.wanted
        if wanted is not None and wanted.node != BOTH:
            self._tell("systemctl", "--user", "stop", JOINT.name)

    def use(self, node):
        """``node`` is the name of an output, or empty: then this program chooses. With headphones, what was chosen before comes back when they go off."""
        if node in self._near:
            self._guests = [node, *(other for other in self._guests if other != node)]
        else:
            self._guests = []
            self.settings.change(sound=node)
        self._asked = 0.0
        self._settle()

    # -- how loud ------------------------------------------------------------------------------
    @property
    def state(self):
        """(percent, whether it is muted) of the output that is in use."""
        output, aim = self.now.current, self._aim
        if output is None:
            return 0, False
        if aim is not None and aim[0] == output.node and time.monotonic() - aim[3] < TRUST:
            return aim[1], aim[2]
        return output.level, output.muted

    def _change(self, level, muted):
        output = self.now.current
        if output is not None:
            self._aim = output.node, min(100, max(0, level)), muted, time.monotonic()
            self._jobs.put(None)

    def put(self, level):
        """Whoever moves the volume wants to hear something."""
        self._change(level, False)

    def step(self, by):
        self.put((self.state[0] + by) // STEP * STEP if by > 0 else -(-(self.state[0] + by) // STEP) * STEP)

    def mute(self):
        """Or the other way around."""
        level, muted = self.state
        self._change(level, not muted)

    def press(self, by):
        """A button for the volume, in whatever app. Zero: mute."""
        if self.now.current is None:
            return
        if by:
            self.step(by)
        else:
            self.mute()
        level, muted = self.state
        self.note = "Sound is off" if muted else f"Volume {level}%"

    @property
    def testing(self):
        return self._test is not None and self._test.is_alive()

    def test(self, node=""):
        """The test sound, once at a time."""
        if not self.testing:
            self._test = self._play(sample, node, HALF)

    def _play(self, what, node, rate=RATE):
        """It takes a moment, and meanwhile somebody may change the volume. ``node``: at this output, and not where all sound is."""
        there = ("--target", node) if node else ()
        thread = threading.Thread(target=lambda: self._tell("pw-cat", "--playback", *there, "--rate", str(rate), *RAW, "-", data=what()), daemon=True, name="test sound")
        thread.start()
        return thread

    def page(self, words):
        """For the pages: how things are, after a change if somebody wants one."""
        node, level = words.get("output"), words.get("level")
        if node == "" or node in [output.node for output in self.now.outputs]:
            self.use(node)
        if type(level) is int and 0 <= level <= 100:
            self.put(level)
        if words.get("test") is True:
            self.test()
        (level, muted), chosen, on = self.state, self.chosen, self.now.current
        return {"there": self.there, "level": 0 if muted else level, "line": self.line, "on": on.name if on else "", "chosen": chosen.node if chosen else "",
                "outputs": [{"node": output.node, "name": output.name} for output in self.now.outputs]}

    def near(self):
        """{address: output} of the headphones and speakers with Bluetooth that are here."""
        return {found[1].replace("_", ":").upper(): output.node for output in self.now.outputs if (found := NEAR.match(output.node))}

    # -- the second thread ------------------------------------------------------------------------
    def _work(self):
        done = None
        while not self._over.is_set():
            try:
                job = self._jobs.get(timeout=max(0.0, min(LOOK, self._check - time.monotonic())))
            except queue.Empty:
                if time.monotonic() >= self._check:
                    self._check = math.inf
                    self._make_sure()
                    continue
                self._look()
                continue
            if job is None:     # only the newest level counts
                aim, output = self._aim, self.now.current
                if aim is not None and aim != done and output is not None and output.node == aim[0]:
                    done = aim
                    for number in output.parts:
                        self._tell("wpctl", "set-volume", str(number), f"{aim[1] / 100:.2f}")
                        if aim[2] != output.muted:
                            self._tell("wpctl", "set-mute", str(number), str(int(aim[2])))
            elif callable(job):
                job()
            else:
                self._tell(*job)

    @staticmethod
    def _tell(*command, data=None, check=True):
        lasts = len(data) / HALF / 4 if data else 0
        try:
            subprocess.run(command, env=ALONE, input=data, stdin=subprocess.DEVNULL if data is None else None, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=8 + lasts, check=check)
        except (OSError, subprocess.SubprocessError) as error:
            log.warning("the sound does not obey: %s", error)

    def close(self):
        self._over.set()
        if self._listener is not None:
            self._listener.kill()


class Copy:
    """``with Copy() as line``: a socket that gives what comes out at the moment as raw sound, whatever the volume is."""

    def __enter__(self):
        self._line, theirs = socket.socketpair()
        with theirs:
            try:
                self._recorder = subprocess.Popen(["pw-cat", "--record", "-P", "{ stream.capture.sink = true }", "--latency", "20ms", "--rate", str(RATE), *RAW, "-"], stdout=theirs, stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL)  # noqa: S607
            except OSError:
                self._line.close()
                raise
        return self._line

    def __exit__(self, *_):
        self._line.close()
        self._recorder.kill()
        self._recorder.wait()
