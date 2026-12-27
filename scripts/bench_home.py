#!/usr/bin/env python3
"""What Pi Home costs: Python for each frame of the home screen, and what its threads do beside that.

    python3 scripts/bench_home.py               takes about half a minute, and needs no display
    python3 scripts/bench_home.py --display     draws for real, into a window that nobody sees
    python3 scripts/bench_home.py --profile     also tells which functions take the time

Nothing real is touched. The settings are in a temporary folder, and the devices and Wi-Fis
are invented. The programs that Pi Home calls (busctl, bluetoothctl, nmcli and iw) are replaced
by stand-ins, and their time does not count. So this tells how often each one is started, but
not what that costs. The threads have a clock of their own, and live through ten minutes.

A frame may take 16.7 ms on a Raspberry Pi 3, with the graphics driver. In Python, it is about
ten times slower than a PC, so on a PC a median of 0.5 ms is a good goal.
"""

import argparse
from collections import Counter
import cProfile
import ctypes as C
from dataclasses import replace
import os
from pathlib import Path
import pstats
import subprocess  # the original. The modules of Pi Home get another one
import sys
import tempfile
import time
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT), str(ROOT / "tests")]
os.environ |= {"PYGAME_HIDE_SUPPORT_PROMPT": "1", "SDL_AUDIODRIVER": "dummy"}

from air import Air
import pygame

from pi_home import bluetooth, gl, keeper, network, nm, settings
from pi_home.apps import App
from pi_home.bluetooth import Bluetooth, Device
from pi_home.screen import Screen

FRAMES, WARM = 1200, 60         # frames that are measured, and before that
STEP = 8                        # frames between two presses while somebody moves
MANY = 30                       # devices
SECONDS, SETTLE = 600, 180      # that the threads live through, and before that
BESIDE = 10                     # seconds for frames and a thread at the same time
KINDS = "input-gaming", "input-keyboard", "input-mouse", "phone", "audio-headset", "computer"
RADIO = "/org/bluez/hci0"
INPUTS = "\n\n".join(f'I: Bus={bus} Vendor=045e Product=0b13 Version=0509\nN: Name="Device {number}"\nP: Phys=usb-3f980000.usb-1.{number}/input0\n'
                     f"S: Sysfs=/devices/virtual/input/input{number}\nU: Uniq={unique}\nH: Handlers=kbd event{number} js{number}\nB: PROP=0\nB: EV=20000b\nB: KEY=7fff000000000000 100040000000 0 0\nB: ABS=3003f"
                     for number, (bus, unique) in enumerate((("0005", "aa:00:00:00:00:00"), ("0003", ""), ("0003", ""), ("0000", ""), ("0000", "")))) + "\n\n"
WIRELESS = "Inter-| sta-|   Quality        |   Discarded packets\n face | tus | link level noise |  nwid  crypt\n wlan0: 0000   50.  -60.  -256        0      0\n"


# -- frames ---------------------------------------------------------------------------------
class NoGraphics:
    """Takes every call and does nothing, so only the time of Pi Home counts."""

    def __init__(self):
        self.names, self.calls = 0, 0
        nothing = C.cast((C.cdll.ucrtbase if sys.platform == "win32" else C.CDLL(None)).abs, C.c_void_p).value
        for name, (result, *arguments) in gl._SIGNATURES.items():
            setattr(self, name, C.CFUNCTYPE(result, *arguments)(nothing))
        self.glGetString, self.glGetError = (lambda _what: b"nothing"), (lambda: 0)
        self.glGetProgramiv = lambda _program, _what, answer: setattr(answer._obj, "value", 1)

    def one(self, _generator):
        self.names += 1
        return self.names


def without_graphics(width, height, **_):
    pygame.display.init()
    pygame.display.set_mode((width, height), pygame.HIDDEN)
    return NoGraphics()


def devices():
    return tuple(Device(f"AA:00:00:00:00:{number:02X}", f"Wireless Device {number}", ("pad", "keyboard", "mouse", "phone", "sound", "computer")[number % 6], number < 6, number < 2, 80 if number < 2 else None)
                 for number in range(MANY))


def places():
    return tuple(nm.Place(f"Network {number}", 95 - number * 4, "password") for number in range(20))


def home(folder, **more):
    """The home screen with four apps, a Wi-Fi, a hotspot and Bluetooth."""
    now = network.Now(ready=True, radios=1, cable="off", wifi="Network 0", wifi_address="192.168.1.50", signal=70, level=-65, hotspot=True, guests=2, ssid="Pi Home", places=places(), known=frozenset({"Network 0"}))
    net, radio = SimpleNamespace(now=now, look=lambda **_: None, settings=settings.Settings()), Bluetooth()
    radio._radio, radio._devices = RADIO, devices()
    apps = [App(id=str(number), name=f"App number {number}", about="What this app is about, in one line", cover=None, folder=folder, command=["x"]) for number in range(4)]
    return Screen(apps, net.settings, net=net, radio=radio, hidden=True, **more)


def news(screen):
    """What the threads do each second: the same as before, in new objects."""
    screen.radio._devices = devices()
    screen.net.now = replace(screen.net.now, places=places(), known=frozenset({"Network 0"}))


def draw(screen, words=(), profile=None):
    """The times of the frames in milliseconds. ``words``: what somebody presses, one after the other."""
    times = []
    for number in range(WARM + FRAMES):
        if number % 60 == 0:
            news(screen)
        screen.pads.idle = min(screen.pads.idle, 1.0) if words is not None else 1e3
        if words and number % STEP == 0:
            screen.pads.words.append(words[number // STEP % len(words)])
        if profile and number >= WARM:
            profile.enable()
        began = time.perf_counter()
        screen.frame(1 / 60)
        quads = screen.pen._used
        screen.pen.finish()
        times.append((time.perf_counter() - began) * 1000)
        if profile:
            profile.disable()
    return sorted(times[WARM:]), quads


def frames(folder, profile):
    print(f"{'EACH FRAME, in ms':44}{'best 10%':>9}{'median':>9}{'95%':>9}{'worst':>9}{'quads':>8}")
    screen = home(folder)

    def closed():
        screen.panel, screen.row = None, 0

    def wifis():
        closed()
        screen.connect.quick()

    def near():
        closed()
        screen.devices.show()

    down = ("down",) * 24 + ("up",) * 24
    for name, prepare, words in (
        ("the apps, nobody does anything", closed, ()), ("the apps, somebody moves", closed, ("right", "right", "right", "left", "left", "left", "down", "right", "up", "up", "left", "down")),
        ("20 Wi-Fis", wifis, ()), ("20 Wi-Fis, somebody moves", wifis, down), (f"{MANY} Bluetooth devices", near, ()), (f"{MANY} Bluetooth devices, somebody moves", near, down),
        ("the screen saver", closed, None),
    ):
        prepare()
        times, quads = draw(screen, words, profile)
        tell(name, times, quads)
    screen.close()


def tell(name, times, last):
    print(f"{name:44}{''.join(f'{times[min(len(times) - 1, int(len(times) * share))]:9.3f}' for share in (0.1, 0.5, 0.95, 1))}{last:>8}")


def together(folder):
    """Sixty frames a second, while the thread for Bluetooth reads what busctl has written. Python does one thing at a time, so frames have to wait for that."""
    screen, text, times = home(folder), bluez(), []

    def draw():
        began = time.perf_counter()
        screen.pads.idle = 0.0
        screen.frame(1 / 60)
        screen.pen.finish()
        times.append((time.perf_counter() - began) * 1000)
        return began

    for _ in range(WARM):       # the first one loads the letters and pictures of the home screen
        draw()
    screen.devices.show()
    draw()
    first = times.pop()         # all of its words and the frame of the choice are new
    times.clear()
    bluetooth.subprocess, bluetooth.INPUTS = Programs(lambda _words, **_: SimpleNamespace(returncode=0, stdout=text, stderr="")).module(), folder / "none"
    bluetooth.shutil = SimpleNamespace(which=lambda name: name)
    screen.radio.start()
    until = time.perf_counter() + BESIDE
    while time.perf_counter() < until:
        time.sleep(max(0.0, draw() + 1 / 60 - time.perf_counter()))
    screen.radio.close()
    screen.radio.join()
    screen.close()
    print(f"\n{'FRAMES BESIDE THE THREAD, in ms':44}{'best 10%':>9}{'median':>9}{'95%':>9}{'worst':>9}{'late':>8}")
    tell(f"{MANY} Bluetooth devices, {BESIDE} seconds", sorted(times), sum(time > 1000 / 60 for time in times))
    print(f"{'the frame in which this list opens':44}{first:36.3f}")


# -- threads ----------------------------------------------------------------------------------
class Programs:
    """Counts what is started, and for how long the stand-ins have worked."""

    def __init__(self, answer):
        self.answer, self.started, self.seconds = answer, Counter(), 0.0

    def run(self, words, **more):
        began = time.perf_counter()
        self.started[next(Path(word).name for word in words if not word.endswith("sudo") and not word.startswith("-"))] += 1
        try:
            return self.answer(words, **more)
        finally:
            self.seconds += time.perf_counter() - began

    def begin(self, words, **_):
        """One that goes on beside Pi Home."""
        self.run(words)
        quiet = SimpleNamespace(read=lambda _most: "", write=lambda _text: None, flush=lambda: None, close=lambda: None)
        return SimpleNamespace(stdin=quiet, stdout=quiet, poll=lambda: None, kill=lambda: None, wait=lambda: 0)

    def module(self):
        return SimpleNamespace(run=self.run, Popen=self.begin, PIPE=subprocess.PIPE, DEVNULL=subprocess.DEVNULL, TimeoutExpired=subprocess.TimeoutExpired, SubprocessError=subprocess.SubprocessError)


def bluez(count=MANY):
    """What busctl writes with so many devices around."""
    text = [f'a{{oa{{sa{{sv}}}}}} {count + 1} "{RADIO}" 1 "org.bluez.Adapter1" 3 "Alias" s "Pi" "Powered" b true "Discovering" b true']
    for number in range(count):
        address, services = f"AA:00:00:00:00:{number:02X}", " ".join(f'"0000{number:02x}{service:02x}-0000-1000-8000-00805f9b34fb"' for service in range(6))
        text.append(f'"{RADIO}/dev_{address.replace(":", "_")}" 3 "org.freedesktop.DBus.Introspectable" 0 "org.bluez.Device1" 17 "Address" s "{address}" "AddressType" s "public" "Name" s "Wireless Device {number}" '
                    f'"Alias" s "Wireless Device {number}" "Class" u 1288 "Icon" s "{KINDS[number % len(KINDS)]}" "Paired" b {str(number < 6).lower()} "Bonded" b {str(number < 6).lower()} "Trusted" b false "Blocked" b false '
                    f'"LegacyPairing" b false "RSSI" n -61 "Connected" b {str(number < 2).lower()} "UUIDs" as 6 {services} "Modalias" s "usb:v045Ep0B13d0509" "Adapter" o "{RADIO}" '
                    f'"ManufacturerData" a{{qv}} 1 76 ay 24 {" ".join(str(byte) for byte in range(24))} "org.freedesktop.DBus.Properties" 0')
    return " ".join(text) + "\n"


def live(name, step, programs, pause, sleep, profile):
    """Let a thread live for ten minutes, with ``pause`` seconds between two turns, and tell what it has done."""
    for _ in range(round(SETTLE / pause)):
        step()
        sleep(pause)
    programs.started.clear()
    turns, times = round(SECONDS / pause), []
    for _ in range(turns):
        before, began = programs.seconds, time.perf_counter()
        if profile:
            profile.enable()
        step()
        if profile:
            profile.disable()
        times.append((time.perf_counter() - began - (programs.seconds - before)) * 1000)
        sleep(pause)
    started = ", ".join(f"{program} {count * 60 / SECONDS:.1f}" for program, count in programs.started.most_common()) or "none"
    print(f"{name:44}{sum(times) / SECONDS:9.3f}{max(times):9.3f}   {started}")


def near(folder, profile):
    """The thread for Bluetooth."""
    text, bluetooth.INPUTS, bluetooth.easy = bluez(), folder / "devices", lambda: lambda: None      # a pause is no work
    bluetooth.INPUTS.write_text(INPUTS)
    for name, watched, looked in ("Bluetooth: an app is on", False, False), ("Bluetooth: the home screen", True, False), (f"Bluetooth: the list, {MANY} devices", True, True):
        now, programs = [1000.0], Programs(lambda _words, **_: SimpleNamespace(returncode=0, stdout=text, stderr=""))
        bluetooth.subprocess = programs.module()
        radio = Bluetooth(clock=lambda now=now: now[0])

        def step(radio=radio, watched=watched, looked=looked):
            if watched:
                radio.watch()
            if looked:
                radio.look()
            radio.step()

        def sleep(seconds, now=now):
            now[0] += seconds

        live(name, step, programs, 0.501, sleep, profile)


def far(folder, profile):
    """The thread for the network."""
    keeper.PROC, nm.LEVELS = folder / "route", folder / "wireless"
    keeper.PROC.write_text("Iface\tDestination\tGateway\n")
    nm.LEVELS.write_text(WIRELESS)
    for name, how, known, looked in (("network: Wi-Fi and hotspot", "always", True, False), ("network: the same, with the list of Wi-Fis", "always", True, True),
                                     ("network: the hotspot alone", "always", False, False), ("network: Wi-Fi without a hotspot", "never", True, False)):
        nm.SYSTEM = Path(tempfile.mkdtemp(dir=folder))
        air = Air(nm.SYSTEM, radios=("wlan0",), usb=())
        for number in range(20):
            air.net(f"Network {number}", "correct horse", signal=95 - number * 4)
        if known:
            air.cons["wifi-1"] = {"id": "Network 0", "ssid": "Network 0", "mode": "sta", "psk": "correct horse", "auto": True, "hidden": False}
        programs = Programs(air.run)
        nm.subprocess, nm.time, keeper.time = programs.module(), SimpleNamespace(sleep=air.sleep), SimpleNamespace(sleep=air.sleep, monotonic=lambda air=air: air.now)
        wishes = settings.Settings()
        wishes.change(hotspot=how)
        keep = keeper.Keeper(wishes, clock=lambda air=air: air.now)

        def step(keep=keep, looked=looked):
            if looked:
                keep.look()
            keep.step()

        live(name, step, programs, 1.0, air.sleep, profile)


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--display", action="store_true", help="draw for real, into a window that nobody sees")
    parser.add_argument("--profile", action="store_true", help="also tell which functions take the time")
    options = parser.parse_args()
    profile = cProfile.Profile() if options.profile else None
    with tempfile.TemporaryDirectory() as name:
        folder = Path(name)
        settings.FILE, os.environ["RUNTIME_DIRECTORY"] = folder / "settings.json", name
        real = gl.open_context
        gl.open_context = (lambda *words, **more: real(*words, **{**more, "vsync": False})) if options.display else without_graphics
        if not options.display:
            pygame.display.flip = lambda: None
        print(f"Python {sys.version.split()[0]} on {sys.platform}, {'with' if options.display else 'without'} the graphics driver\n")
        frames(folder, profile)
        together(folder)
        print(f"\n{'THREADS, in ms':44}{'a second':>9}{'longest':>9}   programs started in a minute")
        near(folder, profile)
        far(folder, profile)
    if profile:
        pstats.Stats(profile).sort_stats("tottime").print_stats(30)


if __name__ == "__main__":
    main()
