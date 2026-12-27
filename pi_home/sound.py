"""Where the sound comes out, and how loud it is.

PipeWire mixes the sound of all programs and gives it to one of the outputs: the audio
jack, a TV at HDMI, or something at USB. An app only plays to "default" and does not have
to know about any of this. ``pw-dump`` tells what there is, and tells again when something
changes. It costs nothing in between.

Until somebody chooses an output, this program does. It changes with what is plugged in:
speakers at USB come first, because somebody has just put them there. Then a display that
has speakers, and then the jack.
"""

from dataclasses import dataclass, replace
import json
import logging
import queue
import shutil
import socket
import subprocess
import threading
import time

import numpy as np

from . import presence

log = logging.getLogger(__name__)

BOTH = "pi_home_both"   # an output that plays through the TV and the jack at the same time, see sound.sh
NAMES = {"jack": "Audio jack", "hdmi": "TV or monitor (HDMI)", "both": "TV and audio jack together"}
ORDER = "hdmi", "jack", "both", "usb", "bluetooth", "board"
STEP = 5                # percent for each press
RETRY = 3.0             # seconds until PipeWire is looked for again
LOOK = 5.0              # seconds between two looks at the display
TRUST = 1.0             # seconds in which a level counts that has been asked for but not confirmed
RATE = 48_000
RAW = "--rate", str(RATE), "--channels", "2", "--format", "s16", "--raw"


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


def read(things):
    """What pw-dump tells, as {number: thing}, in the words of this program."""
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
    """The one that somebody most likely wants to hear, or None. ``speakers``: whether the display has any."""
    def rank(output):
        if output.kind == "both":
            return 5
        if output.kind == "hdmi":
            return 1 if speakers else 4
        if output.kind == "jack":
            return 2
        return 3 if output.records else 0       # a recorder or a webcam is there for something else
    return min(outputs, key=rank, default=None)


def chime():
    """A tone at the left and then a higher one at the right, as raw sound."""
    def tone(start, pitch):
        t = np.arange(int(RATE * 1.6)) / RATE - start
        return np.where(t < 0, 0, np.clip(t * 200, 0, 1) * np.exp(-5 * np.maximum(t, 0)) * (np.sin(2 * np.pi * pitch * t) + 0.3 * np.sin(4 * np.pi * pitch * t)))
    return (np.stack([tone(0, 523.25), tone(0.6, 783.99)], 1) * 11_000).astype("<i2").tobytes()


class Sound(threading.Thread):
    """``now`` says how things are. What people ask for is done by a second thread, so nobody has to wait."""

    def __init__(self, settings, speakers=presence.speakers):
        super().__init__(daemon=True, name="sound")
        self.settings, self.now, self.note = settings, Now(), ""        # note: what a button has done, for the display
        self._speakers, self._heard = speakers, speakers()
        self._things, self._jobs, self._over, self._listener = {}, queue.SimpleQueue(), threading.Event(), None
        self._aim = None        # (node, level, muted, since when) that has been asked for
        self._asked = 0.0       # when PipeWire was last told which output to use
        self._worker = threading.Thread(target=self._work, daemon=True, name="sound work")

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
            self._things, self.now = {}, Now()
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
        for thing in changes:
            if thing.get("info", True) is None:     # it is gone
                self._things.pop(thing["id"], None)
            elif not thing.get("type", "").endswith((":Node", ":Device", ":Metadata")):
                continue
            else:
                self._things[thing["id"]] = _merged(self._things.get(thing["id"], {}), thing)
        before, self.now = self.now, read(self._things)
        if [output.node for output in before.outputs] != [output.node for output in self.now.outputs]:
            log.info("sound can come out of: %s", ", ".join(output.name for output in self.now.outputs) or "nothing")
            self._asked = 0.0
        self._settle()

    # -- which output -------------------------------------------------------------------------
    @property
    def wanted(self):
        """The one that somebody has chosen, as long as it is there."""
        now = self.now
        return next((output for output in now.outputs if output.node == self.settings.sound), None) or best(now.outputs, self._heard)

    def _settle(self):
        wanted, now = self.wanted, time.monotonic()
        if wanted is not None and wanted.node != self.now.on and now - self._asked > RETRY:
            self._asked = now
            log.info("the sound comes out of: %s", wanted.name)
            self._jobs.put(("pw-metadata", "-n", "default", "0", "default.configured.audio.sink", json.dumps({"name": wanted.node})))

    def use(self, node):
        """``node`` is the name of an output, or empty: then this program chooses."""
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

    def test(self):
        """It takes a moment, and meanwhile somebody may change the volume."""
        threading.Thread(target=lambda: self._tell("pw-cat", "--playback", *RAW, "-", data=chime()), daemon=True, name="chime").start()

    # -- the second thread ------------------------------------------------------------------------
    def _work(self):
        done = None
        while not self._over.is_set():
            try:
                job = self._jobs.get(timeout=LOOK)
            except queue.Empty:
                self._heard = self._speakers()      # a display may have come or gone
                self._settle()
                continue
            if job is None:     # only the newest level counts
                aim, output = self._aim, self.now.current
                if aim is not None and aim != done and output is not None and output.node == aim[0]:
                    done = aim
                    for number in output.parts:
                        self._tell("wpctl", "set-volume", str(number), f"{aim[1] / 100:.2f}")
                        if aim[2] != output.muted:
                            self._tell("wpctl", "set-mute", str(number), str(int(aim[2])))
            else:
                self._tell(*job)

    @staticmethod
    def _tell(*command, data=None):
        try:
            subprocess.run(command, input=data, stdin=subprocess.DEVNULL if data is None else None, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=8, check=True)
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
                self._recorder = subprocess.Popen(["pw-cat", "--record", "-P", "{ stream.capture.sink = true }", "--latency", "20ms", *RAW, "-"], stdout=theirs, stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL)  # noqa: S607
            except OSError:
                self._line.close()
                raise
        return self._line

    def __exit__(self, *_):
        self._line.close()
        self._recorder.kill()
        self._recorder.wait()
