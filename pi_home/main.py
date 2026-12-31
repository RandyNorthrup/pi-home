"""Shows the home screen, runs the chosen app, and comes back when it has ended."""

import argparse
import contextlib
import logging
import os
from pathlib import Path
import signal
import socket
import subprocess
import sys
import threading
import time

# Raspberry Pi OS Lite has no desktop. SDL then draws straight to the display.
if sys.platform == "linux" and not os.environ.get("DISPLAY") and not os.environ.get("WAYLAND_DISPLAY"):
    os.environ.setdefault("SDL_VIDEODRIVER", "kmsdrm")

import pygame

from . import apps as shelf, console, letters, network, presence, remote, system
from .ahead import Ahead
from .bluetooth import Bluetooth
from .button import HomeButton
from .controls import HOME, TYPING, Said
from .files import Files
from .idle import Idle
from .keeper import Keeper
from .presence import FIRST
from .screen import Screen, run
from .server import Page
from .settings import Settings
from .share import Share
from .sound import Sound
from .storage import Storage
from .store import Store
from .supply import Supply
from .upload import PORT as FILES_PORT, Desk
from .watch import PORT as WATCH_PORT, Around, Sign, Watch

log = logging.getLogger("pi_home")

PATIENCE = 12.0         # seconds that an app gets to end by itself
AT_ONCE = 3.0           # an app that ends with an error so soon has never worked
LOADING = 40.0          # seconds after which an app gets the display even if it has not asked for it, and counts as open even if it has promised to say so and has not
OPENS = 2.5             # seconds until an app that says nothing about its buttons counts as open, from when it has got the display
SHELF = 5.0             # seconds until the next look whether somebody has put an app into its folder, or taken it away


class Nearby(Around):
    """What the page with the display and its buttons learns from this program, and may do."""

    def __init__(self, home):
        self.home = home

    def controls(self):
        app, stage = self.home.app, self.home.stage
        if app is not None:
            return self.home.said.controls(app.controls)
        keys = stage[0].keys if stage is not None else None
        return HOME if keys is None else {**TYPING, "secret": keys.private}

    def is_loading(self):
        """Whether the app that is on cannot hear a press yet. An app that says what its buttons do is ready when it says so."""
        home = self.home
        return home.app is not None and (home.stage is not None or not home.said.data and time.monotonic() - home.given < (LOADING if home.app.tells else OPENS))

    def has_page(self):
        app = self.home.app
        return app is not None and (app.page or self.home.said.wants_page)

    def colors(self):
        app = self.home.app
        return app.colors if app is not None else None

    def remote_at(self):
        return self.home.button.remote_at

    def hotspot(self):
        now = self.home.net.now
        return now.ssid if now.hotspot else None if self.home.settings.hotspot == "never" or not now.radios else ""

    def go_home(self):
        if self.home.app is None:
            return False
        self.home.button.pressed.set()
        return True

    def write(self, text):
        stage = self.home.stage
        if self.home.app is not None or stage is None or stage[0].keys is None:
            return False
        stage[0].typed.extend(text)
        return True


class Home:
    def __init__(self, settings, *, port=8080, hidden=False):
        self.settings, self.port, self.hidden = settings, port, hidden
        self.over, self.wanted, self.child = threading.Event(), None, None      # wanted: the app that a phone has asked for
        self.app, self.said = None, Said()      # the app that is on, and what it says about its buttons
        self.given = 0.0        # when that app has got the display
        self.early = None       # (app, line, when it began) of an app that loads already while its tile still grows
        self.stage = None       # the home screen and its page, while they show the picture of an app that is loading
        self.pictures = {}      # of the apps, see Screen. They stay in memory while an app is on, about 0.6 MB each
        self.sound = Sound(settings)
        self.sound.start()
        self.supply, self.weak, self.told = Supply(), None, False      # weak: (app, seconds without enough power, seconds) of the last app, until somebody has seen it
        self.supply.start()
        self.ahead = Ahead(low=lambda: self.supply.low)
        self.ahead.start()
        self.idle = Idle(settings, self.supply, after=self.ahead.forget)     # what apps do while nobody is here
        self.button = HomeButton(volume=self.sound.press, agree=lambda: self.watch.asking.agree())
        self.net, self.door, self.watch = network.Plain(), None, None
        if network.REDIRECT.exists():  # network.sh has been here
            self.net = Keeper(settings, is_watched=lambda: self.watch is not None and self.watch.watching > 0)
            self.net.start()
        self.radio = Bluetooth(plays=self.sound.near)
        self.radio.start()
        self.door = open_door()
        self.store = Store()
        self.store.start()
        self.files, self.share = Files(), Share()
        self.storage = Storage(self.store, self.files)      # it starts with the first home screen, because it has to know the folders of the apps
        self.desk = Desk(self.files, door=self.door, share=self.share, net=self.net, port=FILES_PORT if port else 0, home=port)     # it stays while an app is on
        self.watch = Watch(settings, self.door, port=WATCH_PORT if port else 0, sound=self.sound, supply=self.supply, around=Nearby(self))     # so does this one
        self.button.start()
        if self.door is not None:
            self.door.free = self._is_free
        self.plug = presence.Plug()
        self.notice, self.stale = "", False         # what somebody has to do, for the home screen, and whether it has to start again
        if system.is_old():
            system.renew(self._renewed)

    def _is_free(self, address):
        """Whether a phone needs no code. Without a display nobody could read one. Then the password of the hotspot is enough, or being paired, or being the first one after the power came."""
        if presence.display():
            return False
        now, near = self.net.now, address.rpartition(".")[0]
        ours = [own.split(":")[0].rpartition(".")[0] for own in (now.portal if now.hotspot else "", now.bluetooth) if own]
        return near in ours or not len(self.watch.phones) and presence.awake() < FIRST

    def _renewed(self, trouble):
        """The installer has run again."""
        self.notice, self.stale = trouble, not trouble

    def stop(self, *_):
        """The system wants the home screen to end."""
        self.over.set()

    def run(self):
        apps, focus, message = shelf.find(), "", ""
        resume = next((app for app in apps if app.id == self.settings.running), None)
        if resume is not None:
            focus = resume.id
            if self.settings.start == "last":
                message = self.play(resume)
        while not self.over.is_set():
            chosen, message = self.show(shelf.find(), focus, message), ""
            if chosen is None:
                self._give_up()
                continue
            what, how = chosen
            if what == "renew":
                log.info("Pi Home starts again, because it has a new version of itself")
                return  # the system starts it again
            if what == "power":
                self.settings.change(running="")
                if self.power(how):
                    self.over.wait(30)  # the system ends this program. Until then the display stays black
                    return
                focus, message = "", "The system did not allow that."
                continue
            focus, message = how.id, self.play(how)

    # -- the home screen ----------------------------------------------------------------
    def show(self, apps, focus, message):
        """Returns what somebody has chosen, or None when the system wants to end."""
        self.wanted = None
        self.files.prepare(apps)
        self.ahead.know(apps)
        if self.storage.ident is None:
            self.storage.start()
        changes, desk, watch = self.store.now.changes, self.desk if self.desk.has_door else None, self.watch if self.watch.there else None
        page = Page(apps, self._want, self.port, net=self.net, radio=self.radio, door=self.door, store=self.store, desk=desk, watch=watch, sound=self.sound, storage=self.storage, supply=self.supply)
        screen = Screen(apps, self.settings, net=self.net, radio=self.radio, door=self.door, store=self.store, desk=desk, watch=watch, sound=self.sound, storage=self.storage, supply=self.supply, idle=self.idle, pictures=self.pictures, focus=focus, message=message, hidden=self.hidden)

        shelved, look = shelf.stamp(), time.monotonic() + SHELF

        def ask():
            nonlocal changes, shelved, look
            now, by_hand = self.store.now, False
            if time.monotonic() > look and not now.waiting and screen.leaving is None:
                before, shelved, look = shelved, shelf.stamp(), time.monotonic() + SHELF
                by_hand = shelved != before
            self.plug.look()
            self.idle.look(screen.apps, screen.pads.idle, bool(now.waiting or self.storage.now.busy or self.storage.now.short or self.files.coming() or self.ahead.reading), self.files.place)     # first of all: whatever is chosen finds the Raspberry Pi free
            if screen.leaving is not None and self.early is None:
                self.early = self._begin(screen.leaving[0], early=True)
            self.ahead.choose(screen.tile, busy=bool(now.waiting) or self.files.coming() or self.idle.works)
            if (now.changes != changes or by_hand) and screen.leaving is None:
                changes, found = now.changes, shelf.find()
                screen.renew(found)
                page.renew(found)
                self.files.prepare(found)
            if self.notice and screen.panel is None and screen.shop is None and screen.leaving is None:
                screen.say("Almost done", self.notice)
                self.notice = ""
            if self.weak and screen.panel is None and screen.shop is None and screen.leaving is None:
                screen.supplying.tell(*self.weak)
                self.weak, self.told = None, True
            if self.wanted is not None:
                screen.start(self.wanted)
                if screen.leaving is None:  # the store is busy with it
                    self.wanted = None
                    page.starting = ""
            if (now.restart or self.stale) and not now.waiting and not self.files.coming() and screen.leaving is None:
                screen.result = "renew", None
            if self.over.is_set():
                screen.result = "end", None

        self.stage = screen, page
        result = "end", None
        try:
            result = run(screen, ask)
        finally:
            self.idle.end()
            if result[0] != "start" or not result[1].handover or os.name != "posix":
                self.leave()
        return None if result[0] == "end" else result

    def leave(self):
        """Give the display and the port of the page away. The app needs both."""
        if self.stage is not None:
            (screen, page), self.stage = self.stage, None
            self.plug.rest()
            screen.close()
            page.close()

    def _want(self, app):
        self.wanted = app

    # -- an app -----------------------------------------------------------------------------
    def play(self, app):
        """Run it until it ends or somebody wants to go home. Returns what went wrong, or nothing."""
        going, self.early = self.early, None
        if going is None:
            if not self.store.play(app.id):
                return f"{app.name} is just being changed. Please wait a moment."
            going = self._begin(app)
        try:
            return self._play(app, going)
        finally:
            self._rest()

    def _rest(self):
        self.app = None
        self.files.playing = self.watch.playing = ""
        self.ahead.rest()
        self.storage.rest()
        self.store.rest()

    def _give_up(self):
        """The system ends everything while an app loads."""
        if self.early is not None:
            (_, line, _), self.early = self.early, None
            if line is not None:
                line.close()
            if self.child is not None:
                self.end(self.child)
                self.child = None
            self._rest()

    def _begin(self, app, *, early=False):
        """Start the program of an app. Returns (app, the line on which it asks for the display, when it began).

        ``early``: as soon as somebody has chosen it. While its tile grows, it loads already. That is only for
        apps that ask for the display. All others take it as soon as they can, so None is returned for them.
        """
        asks = app.handover and os.name == "posix"
        if early and (not asks or not self.store.play(app.id)):
            return None
        group = {"process_group": 0} if os.name == "posix" else {}  # so that everything it starts ends with it
        environment, line, theirs = {**letters.environment(), **os.environ, **app.environment, "PI_HOME": "1", "PI_HOME_FILES": str(self.files.place)}, None, None
        if self.said.path is not None:
            environment["PI_HOME_CONTROLS"] = str(self.said.path)
        if self.watch.on:
            environment["PI_HOME_WATCH_PAGE"] = f":{self.watch.port}/"
        if self.desk.has_door:
            environment["PI_HOME_FILES_PAGE"] = self.desk.ending()
        if isinstance(self.net, Keeper):
            environment["PI_HOME_NETWORK"] = str(self.net.file)
        if asks:
            line, theirs = socket.socketpair()
            environment["PI_HOME_DISPLAY"] = str(theirs.fileno())
            group["pass_fds"] = (theirs.fileno(),)
        log.info("starting %s", app.name)
        self.button.pressed.clear()
        self.said.forget()
        self.given = began = time.monotonic()
        self.app, self.child = app, None
        try:
            self.child = subprocess.Popen(app.command, cwd=app.folder, stdin=subprocess.DEVNULL, env=environment, **group)
            self.ahead.play(app, self.child.pid)
        except (OSError, ValueError) as error:
            log.error("cannot start %s: %s", app.name, error)
        finally:
            if theirs is not None:
                theirs.close()
        self.files.playing = self.watch.playing = app.name
        self.storage.play(app.id)
        return app, line, began

    def _play(self, app, going):
        _, line, began = going
        ended = False
        if self.child is None:
            if line is not None:
                line.close()
            self.leave()
            return f"{app.name} cannot be started."
        note = threading.Thread(target=self.settings.change, kwargs={"running": app.id}, name="note")       # the card may take its time, and the picture must not stand still
        note.start()
        if line is not None:
            with line:
                self.hand_over(line)
        sign = None
        try:
            while self.child.poll() is None:
                self.desk.ending()  # what the app has got for its codes stays good
                sign = self._point(sign)
                if self.button.pressed.wait(0.1) or self.over.is_set():
                    ended = True
                    self.end(self.child)
        finally:
            if sign is not None:
                sign.close()
        code, seconds = self.child.returncode, time.monotonic() - began
        note.join()
        self.child = None
        log.info("%s has ended after %.0f s with %s", app.name, seconds, code)
        short = self.supply.suffered(began)
        if short:
            log.info("%s did not get enough power for %.0f s", app.name, short)
            self.weak = None if self.told else (app.name, short, seconds)     # once is enough. After that, the icon tells it
        if self.over.is_set():
            return ""  # the power goes, or the service restarts. It goes on with this app if the settings say so
        self.settings.change(running="")
        if ended or code == 0:
            return ""
        return f"{app.name} could not start." if seconds < AT_ONCE else f"{app.name} has stopped because of an error."

    def _point(self, sign):
        """The address of the pages leads to the picture of an app that has no page itself. ``sign``: what does so already, or None."""
        needed = self.watch.on and not self.watch.around.has_page()
        if needed and sign is None:
            return Sign(self.watch, self.port)
        if not needed and sign is not None:
            sign.close()
            return None
        return sign

    def hand_over(self, line):
        """Show the picture of the app until it asks for the display, and answer when the display is free."""
        line.setblocking(False)
        clock, until = pygame.time.Clock(), time.monotonic() + LOADING
        while self.child.poll() is None and time.monotonic() < until and not self.over.is_set() and not self.button.pressed.is_set():
            try:
                line.recv(1)
                break
            except BlockingIOError:
                dt = min(0.1, clock.tick(30) / 1000)
            if self.stage is not None:
                screen, _ = self.stage
                pygame.event.get()
                screen.wait(dt)
                screen.pen.finish()
        self.given = time.monotonic()
        self.leave()
        with contextlib.suppress(OSError):
            line.send(b".")

    @staticmethod
    def end(child):
        """Ask an app to end, and insist after a while."""
        posix = os.name == "posix"
        for sign in (signal.SIGTERM, signal.SIGKILL) if posix else (signal.SIGTERM,):
            try:
                if posix:
                    os.killpg(child.pid, sign)
                else:
                    child.terminate()
                child.wait(PATIENCE)
                break
            except ProcessLookupError:
                child.wait()
                break
            except subprocess.TimeoutExpired:
                log.warning("the app does not end by itself")
        if posix:
            try:
                os.killpg(child.pid, signal.SIGKILL)  # helpers that it has left behind
            except ProcessLookupError:
                pass

    # -- power ----------------------------------------------------------------------------------
    @staticmethod
    def power(how):
        """Turn the Pi off or start it again. The installer has allowed exactly these two commands."""
        log.info("the system is asked to %s", how)
        answer = subprocess.run(["/usr/bin/sudo", "-n", "/usr/bin/systemctl", how], capture_output=True, text=True, check=False)
        if answer.returncode:
            log.error("that did not work: %s", answer.stderr.strip())
        return not answer.returncode


def open_door():
    """What lets a phone change the network, pair controllers and get apps. Without its package, that is only possible at the TV."""
    try:
        from .seal import Door
    except ImportError as error:
        log.warning("phones can only start apps: %s", error)
        return None
    place = os.environ.get("RUNTIME_DIRECTORY")     # systemd makes this folder, and only this user can read what is in it
    return Door(Path(place) / "code" if place else None)


def main(arguments=None):
    parser = argparse.ArgumentParser(prog="pi_home", description="A home screen for the Raspberry Pi")
    parser.add_argument("--port", type=int, default=8080, help="port of the page for phones (default: %(default)s)")
    options = parser.parse_args(arguments)
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    home = Home(Settings(), port=options.port)
    for sign in signal.SIGINT, signal.SIGTERM:
        signal.signal(sign, home.stop)
    if sys.platform == "linux":
        remote.introduce()
    with console.quiet():
        home.run()
