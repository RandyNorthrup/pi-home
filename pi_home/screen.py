"""The home screen: a row of apps, a few round buttons, and panels for the rest."""

from collections import deque
from dataclasses import dataclass, field
import functools
import logging
import math
import time
import zlib

import numpy as np
from PIL import Image as Picture
import pygame

from . import network
from .adding import Adding
from .bluetooth import Plain
from .connect import Connect
from .corner import Corner, arcs
from .devices import Devices
from .draw import ASSETS, H, W, Pen, far, rounded
from .hearing import Hearing
from .idling import TITLE as IDLING, Idling
from .looking import ROW as LOOKING, Looking
from .pads import FULL, Pads
from .saver import Saver
from .settings import OPTIONS
from .shop import ORANGE, WHITE, Care, Shop
from .storing import ROW as STORING, Storing
from .supplying import TITLE as SUPPLYING, Supplying

log = logging.getLogger(__name__)

SIDE, GAP, EDGE, ROW = 276, 20, 92, 312     # of the tiles: size, space between them, at both ends, and height of their middle
CORNER = 0.085                              # radius of their corners, as a share of the size
ROUND, ROUND_Y, APART = 80, 548, 124        # the round buttons
COVER = 384                                 # pixels of a cover
GROW, FADE = 0.5, 0.25                      # seconds until an app has the whole display, and until the home screen is there
REST = 1800                                 # seconds of the screen saver until the display stays black
RESTING, SETTLED = 30, 1.0                  # pictures a second when nothing moves, and for how many seconds that has to be so
NAP = 0.004                                 # seconds between two looks at the controllers meanwhile
NEWS = 15.0                                 # seconds that a line about the network or the store stays
ICONS = ("phone", "gear", "power", "pad", "bag", "back", "dot", "arc1", "arc2", "arc3", "cut", "slash", "bluetooth", "link", "cable",
         "keyboard", "mouse", "sound", "computer", "eye", "speaker", "wave1", "wave2", "card", "check", "folder", "up", "down", "bolt")
BAR = W / 2 - 180, W / 2 + 250                # where a bar in a panel begins and ends
MOST = 6                                    # choices of a panel that are seen at once. One more without any lines above them
SPACE, ARROW = 12, 60                       # above the choices that always stay in sight, and beside a long list for its arrows
CORNER_ROW, TILES, BUTTONS = -1, 0, 1       # what somebody goes through with "up" and "down"


@dataclass(frozen=True)
class Look:
    ground: tuple
    text: tuple
    soft: tuple
    accent: tuple
    panel: tuple
    key: tuple
    shade: tuple
    ring: tuple


LOOKS = {
    "light": Look((239, 239, 241), (44, 44, 48), (112, 112, 118), (0, 118, 206), (250, 250, 251), (226, 226, 230), (0, 0, 0), ((0, 172, 224), (62, 224, 200))),
    "dark": Look((41, 41, 44), (245, 245, 247), (166, 166, 172), (92, 226, 222), (58, 58, 62), (78, 78, 84), (255, 255, 255), ((24, 160, 236), (86, 242, 214))),
}


@dataclass
class Choice:
    label: str
    act: object                 # what to do. It returns True if the panel stays. None: this is only something to read
    value: object = None        # a function that says how things are now
    signal: int | None = None   # how well a Wi-Fi is received, in percent
    lock: bool = False
    icon: str = ""
    key: str = ""               # for what may have the same name as another one
    step: object = None         # what "left" and "right" do. It gets -1 or 1
    share: object = None        # a function that says how much of a bar is filled, from 0 to 1
    place: object = None        # what a click on that bar does. It gets such a number
    mark: object = None         # a function that says whether the box in front of it has a check mark
    color: object = None        # a function that says the color of a small square in front of it


@dataclass
class Panel:
    title: str
    choices: list
    lines: tuple = ()
    codes: tuple = ()           # (heading, text of the code, line below it)
    focus: int = 0
    images: list = field(default_factory=list)
    back: object = None         # where "back" leads. None: to the apps
    update: object = None       # called with the panel before each frame
    width: int = 640
    first: int = 0              # the first choice that is seen, if there are more than MOST
    tells: bool = False         # whether it says by itself what happens in the network or the store
    kept: int = 0               # so many choices at the end always stay in sight, below a list that may be long
    rows: int = 0               # how many choices are seen at once, if not MOST
    high: int = 0               # room between the lines and the choices, for a picture
    paint: object = None        # draws it. It gets the look, the left and the upper edge, and the width
    before: int = 0             # the choice in the list that had the focus last

    def __post_init__(self):
        self.focus = next((number for number, choice in enumerate(self.choices) if number >= self.focus and choice.act), 0)

    @property
    def most(self):
        """How many choices are seen at once."""
        return min(self.rows or (MOST if self.lines or self.codes else MOST + 1), len(self.choices))

    @property
    def long(self):
        """Whether the list above the choices that stay in sight has more than is seen. It then gets arrows, because a finger cannot go on beyond its end."""
        return self.kept > 0 and len(self.choices) > self.most

    def jump(self, down):
        """From the list to the choices that stay in sight, or back."""
        end = len(self.choices) - self.kept
        if down and self.focus < end:
            self.before = self.focus
            self.focus = next((number for number in range(end, len(self.choices)) if self.choices[number].act), self.focus)
        elif not down and self.focus >= end:
            self.focus = next((number for number in (self.before, *range(end)) if number < end and self.choices[number].act), self.focus)

    def turn(self, by):
        """Go on in the list by as many choices as are seen, less one."""
        end, far = len(self.choices) - self.kept, max(1, self.most - self.kept - 1)
        at = min(end - 1, max(0, (self.first + self.most - self.kept - 1 if by > 0 else self.first) + by * far))
        self.focus = next((number for number in (*range(at, end), *range(at, -1, -1)) if self.choices[number].act), self.focus)


def ease(t):
    return t * t * (3 - 2 * t)


def plain_cover(app):
    """A colored square for an app without a picture. The color depends on its name."""
    turn = zlib.crc32(app.name.encode()) % 360 / 360
    y, x = np.mgrid[0:1:COVER * 1j, 0:1:COVER * 1j]
    low, high = ([0.5 + 0.4 * math.cos(2 * math.pi * (turn + shift + part)) for part in (0, 0.33, 0.67)] for shift in (0.0, 0.12))
    return np.stack([(a + (b - a) * (x + y) / 2) * 215 for a, b in zip(low, high, strict=True)], -1).astype(np.uint8)


def cover(app):
    if app.cover is not None:
        try:
            with Picture.open(app.cover) as picture:
                side = min(picture.size)
                left, top = (picture.width - side) // 2, (picture.height - side) // 2
                return np.asarray(picture.convert("RGB").resize((COVER, COVER), Picture.Resampling.LANCZOS, (left, top, left + side, top + side)))
        except (OSError, ValueError) as error:
            log.warning("cannot read the picture of %s: %s", app.name, error)
    return plain_cover(app)


@functools.cache
def icons():
    """All of them in a row, as opacity."""
    with Picture.open(ASSETS / "icons.png") as sheet:
        return np.asarray(sheet.convert("L"))


@functools.cache
def signs():
    """{name: opacity} of a padlock, and of the bars for a Wi-Fi: all four, or only the first ones. Drawing them with plates took most of the time of a frame, because a plate is nine pictures."""
    def box(width, height, x, y, w, h, radius):
        """In a picture of this size. Everything is four times as large, for big displays."""
        picture = np.pad(np.clip(0.5 - far(w * 4, h * 4, w * 4, h * 4, radius * 4), 0, 1), ((y * 4, (height - y - h) * 4), (x * 4, (width - x - w) * 4)))
        return picture * 255

    bars = [box(33, 26, number * 9, 18 - number * 6, 6, 8 + number * 6, 2) for number in range(4)]
    lock = np.maximum(box(18, 25, 2, 0, 14, 18, 7) - box(18, 25, 5, 3, 8, 14, 4), box(18, 25, 0, 11, 18, 14, 3))
    return {"lock": lock.astype(np.uint8), **{f"bars{most}": sum(bars[:most]).astype(np.uint8) for most in range(1, 5)}}


class Screen:
    """``result`` says what somebody has chosen: ("start", app), ("power", "poweroff" or "reboot") or None."""

    def __init__(self, apps, settings, *, net=None, radio=None, door=None, store=None, desk=None, watch=None, sound=None, storage=None, supply=None, idle=None, pictures=None, focus="", message="", hidden=False):
        """``pictures`` are the covers as the graphics chip takes them. Whoever shows a screen again and again keeps them for the next one. Covers that are missing there come one by one while the screen is seen."""
        self.apps, self.settings, self.pen, self.pads = apps, settings, Pen(hidden=hidden), Pads()
        self.net, self.radio, self.door = net or network.Plain(), radio or Plain(), door      # radio: Bluetooth. door: shows a code to whoever changes the network with a phone
        self.keys = None        # the keyboard on the display, while somebody types
        self.typed = deque()    # letters from the keyboard of a phone. "\b" deletes one, and "\n" means that this was all
        self.store, self.desk, self.watch = store, desk, watch      # the Pi Store, the page for files, and the one that shows the display, if there are any
        self.sound, self.storage, self.supply, self.idle = sound, storage, supply, idle
        self.heard = self.net.now.busy or self.net.now.note         # the last thing about the network
        self.news = [self.heard, 0.0, "net"]                        # the text, for how many seconds it is still shown, and what it is about
        self.result, self.panel, self.leaving = None, None, None        # leaving: (app, seconds)
        self.at = next((number for number, app in enumerate(apps) if app.id == focus), 0)
        self.row, self.button = TILES if apps else BUTTONS, 0
        self.scroll, self.time, self.shown = self._scroll_to(self.at), 0.0, 0.0
        self.known_time, self.saver, self._told_time = network.clock, None, (None, "")
        self.covers, self._made, self._missing = [], {}, []     # missing: (key, app) of those that are not loaded yet
        self._pictures, self._patient = {} if pictures is None else pictures, pictures is not None
        self.renew(apps)
        self.icons = {name: self.pen.image(icons()[:, n * 128:n * 128 + 128]) for n, name in enumerate(ICONS)}
        self.signs = {name: self.pen.image(picture) for name, picture in signs().items()}
        self.buttons = (("Phone", "phone", (0, 170, 110), self._phone), ("Settings", "gear", (120, 124, 134), self.settings_panel), ("Power", "power", (222, 66, 58), self._power))
        self.shop = None        # the page of the store, while it is open
        if store is not None:
            self.buttons = (("Pi Store", "bag", ORANGE, self._shop), *self.buttons)
        self.connect, self.devices, self.care, self.corner = Connect(self, Panel, Choice), Devices(self, Panel, Choice), Care(self, Panel, Choice), Corner(self)
        self.adding, self.looking, self.hearing = Adding(self, Panel, Choice), Looking(self, Panel, Choice), Hearing(self, Panel, Choice)
        self.storing, self.supplying, self.idling = Storing(self, Panel, Choice), Supplying(self, Panel, Choice), Idling(self, Panel, Choice)
        if message:
            self.say("That did not work", message)

    def say(self, title, text):
        lines = self.pen.lines(text, 23, 740)
        self.panel = Panel(title, [Choice("OK", lambda: False)], tuple(lines), width=640 if len(lines) == 1 else 800)

    def renew(self, apps):
        """Show these apps from now on. One may have come, gone or changed."""
        focus, before = self.apps[self.at].id if self.apps else "", self._made
        self.at = next((number for number, app in enumerate(apps) if app.id == focus), min(self.at, max(0, len(apps) - 1)))
        keys = [(app.id, app.name, str(app.cover), app.cover.stat().st_mtime_ns if app.cover is not None and app.cover.exists() else 0) for app in apps]
        self._made = {key: before.pop(key, None) or (self.pen.image(self._pictures[key]) if key in self._pictures else None) for key in keys}
        for image in before.values():
            if image is not None:
                self.pen.forget(image)
        for key in self._pictures.keys() - self._made.keys():
            del self._pictures[key]
        self.apps = apps
        self._missing = sorted(((key, app) for key, app in zip(keys, apps, strict=True) if self._made[key] is None), key=lambda it: abs(keys.index(it[0]) - self.at), reverse=True)
        self.covers = list(self._made.values())
        while self._missing and (not self._patient or self.covers[self.at] is None):
            self._load()
        if not apps and self.row == TILES:
            self.row = BUTTONS

    def _load(self):
        """The missing cover that is nearest to what is chosen."""
        key, app = self._missing.pop()
        self._pictures[key] = rounded(cover(app), CORNER)
        self._made[key] = self.pen.image(self._pictures[key])
        self.covers = list(self._made.values())

    def _tile(self, number, x, y, side, alpha=1.0):
        """The cover of an app, or a plain tile until it is loaded."""
        if self.covers[number] is not None:
            self.pen.draw(self.covers[number], x, y, side, side, alpha=alpha)
        else:
            self.pen.plate(x, y, side, side, side * CORNER, LOOKS[self.settings.theme].shade, 0.045 * alpha)

    # -- panels ---------------------------------------------------------------------
    def _shop(self):
        self.shop = Shop(self)

    def _phone(self):
        def shows():
            return self.watch is not None and self.watch.on

        def update(panel):
            codes, line = network.codes(self.net.now)
            if shows():         # they lead to the picture with its buttons, and let the phone in
                codes = self.looking.codes(self.net.now) or codes
            panel.lines = (line,) if line else ()
            if codes != panel.codes:  # the hotspot has come or gone
                panel.codes, panel.images = codes, [self._code(text) for _, text, _ in codes]

        self.panel = Panel("Choose with a phone", [*([Choice("Add files", self.adding.from_phone)] if self.desk is not None else []),
                                                  *([Choice("See this display on the phone", self.looking.from_phone)] if self.watch is not None and not shows() else []), Choice("Close", lambda: False)], update=update)
        self.panel.focus = len(self.panel.choices) - 1
        update(self.panel)

    def _code(self, text):
        modules = network.qr(text)
        return self.pen.image(np.dstack([np.where(modules, 0, 255)] * 3 + [np.full(modules.shape, 255)]), smooth=False) if modules is not None else None

    def settings_panel(self, focus=""):
        """``focus``: the label of the row that has it."""
        settings = self.settings

        def turn(name):
            def act():
                options = OPTIONS[name]
                settings.change(**{name: options[(options.index(getattr(settings, name)) + 1) % len(options)]})
                return True
            return act

        choices = [
            Choice("Theme", turn("theme"), lambda: settings.theme.capitalize()),
            Choice("Screen saver after", turn("saver"), lambda: f"{settings.saver} minute{'s' if settings.saver > 1 else ''}"),
            Choice("After power comes back", turn("start"), lambda: "Home screen" if settings.start == "home" else "The app that was on"),
            *([Choice("Files", self.adding.from_settings, self.adding.short)] if self.desk is not None else []),
            Choice("Network", self.connect.show, self.connect.short),
            *([Choice("Bluetooth", self.devices.from_settings, self.devices.short)] if self.radio.now.there else []),
            *([Choice("Sound", self.hearing.from_settings, self.hearing.short)] if self.hearing.there else []),
            *([Choice(LOOKING, self.looking.from_settings, self.looking.short)] if self.watch is not None else []),
            *([Choice("Apps", self.care.show, self.care.short)] if self.store is not None else []),
            *([Choice(STORING, self.storing.from_settings, self.storing.short)] if self.storage is not None else []),
            *([Choice(IDLING, self.idling.from_settings, self.idling.short)] if self.idling.there else []),
            *([Choice(SUPPLYING, self.supplying.from_settings, self.supplying.short)] if self.supplying.there else []),
            Choice("Close", lambda: False),
        ]
        self.panel = Panel("Settings", choices, focus=next((number for number, choice in enumerate(choices) if choice.label == focus), 0))

    def _power(self):
        def leave(how):
            def act():
                self.result = "power", how
            return act

        self.panel = Panel("Power", [Choice("Turn off", leave("poweroff")), Choice("Restart", leave("reboot")), Choice("Cancel", lambda: False)])

    # -- what people do ----------------------------------------------------------------
    @property
    def tile(self):
        """The app that would start now, or None while something else is chosen or in front."""
        return self.apps[self.at] if self.apps and self.row == TILES and self.panel is self.shop is self.leaving is None else None

    def start(self, app):
        """Leave for an app."""
        if self.store is not None and self.store.holds(app.id):
            self._tell(f"{app.name} is not ready yet. One moment.", "store")
        elif self.leaving is None:
            self.panel = self.keys = self.shop = None
            if app in self.apps:
                self.row, self.at = TILES, self.apps.index(app)
            self.leaving, self.pads.idle = [app, 0.0], 0.0

    def _obey(self, word):
        if word == "back" and self.door is not None and self.door.visible:
            self.door.hide()
            return
        if self.keys is not None:
            self.keys.obey(word)
            return
        word = {"done": "ok"}.get(word, word)
        if self.panel is not None:
            self._in_panel(word)
        elif self.shop is not None:
            if not self.shop.obey(word):
                self.shop = None
        elif word == "ok":
            if self.row == TILES:
                self.start(self.apps[self.at])
            elif self.row == CORNER_ROW:
                self.corner.open()
            else:
                self.buttons[self.button][3]()
        elif word in ("up", "down"):
            rows = (CORNER_ROW, TILES, BUTTONS) if self.apps else (CORNER_ROW, BUTTONS)
            self.row = rows[min(len(rows) - 1, max(0, rows.index(self.row) + (1 if word == "down" else -1)))]
        elif word == "back":
            self.row = TILES if self.apps else BUTTONS
        elif word in ("left", "right"):
            by = 1 if word == "right" else -1
            if self.row == TILES:
                self.at = min(len(self.apps) - 1, max(0, self.at + by))
            elif self.row == CORNER_ROW:
                self.corner.step(by)
            else:
                self.button = (self.button + by) % len(self.buttons)

    def _in_panel(self, word):
        panel = self.panel
        if word == "back":
            self.panel = None
            if panel.back:
                panel.back()
        elif word in ("up", "down"):
            for _ in panel.choices:
                panel.focus = (panel.focus + (1 if word == "down" else -1)) % len(panel.choices)
                if panel.choices[panel.focus].act:
                    break
        elif word in ("left", "right"):
            if panel.choices[panel.focus].step:
                panel.choices[panel.focus].step(1 if word == "right" else -1)
            elif panel.kept:
                panel.jump(word == "right")
        elif word == "ok" and not panel.choices[panel.focus].act():
            self.panel = None

    def _point(self, click):
        """What the mouse points at gets the focus, and a click chooses it."""
        if self.pads.pointer is None:
            return
        x, y = self.pads.pointer
        if self.keys is not None:
            self.keys.point(x, y, click)
            return
        if self.panel is not None:
            for by, cx, cy in self._arrows(self.panel) if click else ():
                if abs(x - cx) < 32 and abs(y - cy) < 32:
                    self.panel.turn(by)
                    return
            for number, (cx, cy, w, h) in self._rows(self.panel):
                if abs(x - cx) < w / 2 and abs(y - cy) < h / 2 and self.panel.choices[number].act:
                    self.panel.focus, choice = number, self.panel.choices[number]
                    if click and choice.place and x > BAR[0] - 20:
                        choice.place(min(1.0, max(0.0, (x - BAR[0]) / (BAR[1] - BAR[0]))))
                    elif click:
                        self._in_panel("ok")
                    return
            return
        if self.shop is not None:
            word = self.shop.point(x, y, click)
            if word:
                self._obey(word)
            return
        if self.corner.point(x, y):
            self.row = CORNER_ROW
            if click:
                self._obey("ok")
            return
        for number in range(len(self.apps)):
            if abs(x - self._tile_x(number)) < SIDE / 2 and abs(y - ROW) < SIDE / 2:
                self.row, self.at = TILES, number
                if click:
                    self._obey("ok")
                return
        for number in range(len(self.buttons)):
            if math.hypot(x - self._round_x(number), y - ROUND_Y) < ROUND / 2 + 6:
                self.row, self.button = BUTTONS, number
                if click:
                    self._obey("ok")
                return

    # -- places -------------------------------------------------------------------------
    def _scroll_to(self, number):
        """How far the row has to move to the left so that a tile is seen, with a part of the next one."""
        most = max(0, len(self.apps) * (SIDE + GAP) - GAP + 2 * EDGE - W)
        return min(most, max(0, number * (SIDE + GAP) + SIDE + 2 * EDGE + SIDE / 2 - W))

    def _tile_x(self, number):
        return EDGE + SIDE / 2 + number * (SIDE + GAP) - self.scroll

    def _round_x(self, number):
        return W / 2 + (number - (len(self.buttons) - 1) / 2) * APART

    @staticmethod
    def _size(panel):
        return (max(900, 390 * len(panel.codes)) if panel.codes else panel.width), 118 + 70 * panel.most + 40 * len(panel.lines) + (372 if panel.codes else 0) + panel.high + (SPACE if panel.kept else 0)

    def _rows(self, panel):
        """(number, (middle and size)) of the choices that are seen."""
        width, height = self._size(panel)
        kept = panel.kept
        seen, count, focus = panel.most - kept, len(panel.choices) - kept, panel.focus if panel.focus < len(panel.choices) - kept else panel.first + 1
        panel.first = max(0, min(count - seen, max(focus - seen + 2, min(panel.first, focus - 1))))
        top, less = H / 2 + height / 2 - 24 - 70 * (seen + kept) + 35, ARROW if panel.long else 0
        found = [(panel.first + row, (W / 2 - less / 2, top - (SPACE if kept else 0) + row * 70, width - 56 - less, 60)) for row in range(seen)]
        return found + [(count + row, (W / 2, top + (seen + row) * 70, width - 56, 60)) for row in range(kept)]

    def _arrows(self, panel):
        """(-1 or 1, x, y) of the arrows beside a long list."""
        if not panel.long:
            return []
        x, rows = W / 2 + self._size(panel)[0] / 2 - 28 - 24, self._rows(panel)
        return [(-1, x, rows[0][1][1]), (1, x, rows[panel.most - panel.kept - 1][1][1])]

    # -- frames ---------------------------------------------------------------------------
    @property
    def saving(self):
        """For how many seconds the screen saver has been on. Below zero: it is not on."""
        return self.pads.idle - self.settings.saver * 60 if self.leaving is None else -1.0

    def frame(self, dt, events=()):
        """Draw one. The caller finishes it with ``pen.finish()``."""
        if self._missing and self.shown >= 1:       # the first pictures do not wait for them
            self._load()
        if self.door is not None and self.door.visible or self.store is not None and self.store.now.waiting:
            self.pads.idle = min(self.pads.idle, 5.0)   # somebody has to read the code, or waits for an app
        self.radio.watch()
        self._hear(dt)
        asleep = self.saving > 0
        self.pads.typing = self.keys is not None
        for event in events:
            self.pads.handle(event)
        self.pads.update(dt)
        words, click = self.pads.take()
        letters = self.pads.read()
        if self.leaving is None and not asleep:  # what wakes the display does nothing else
            if letters and self.keys is not None:
                self.keys.type(letters)
            while self.typed and self.keys is not None:
                letter = self.typed.popleft()
                if letter in "\b\n":
                    self._obey("erase" if letter == "\b" else "done")
                else:
                    self.keys.type(letter)
            for word in words:
                self._obey(word)
            if click or self.pads.moved:
                self._point(click)
        self.time += dt
        if self.saving > 2:
            self._draw_saver(self.saving - 2)
            self.shown = 0.0
            return
        self.shown = min(1.0, self.shown + dt / FADE)
        self.scroll += (self._scroll_to(self.at) - self.scroll) * min(1.0, dt * 12)
        pen, look = self.pen, LOOKS[self.settings.theme]
        pen.begin(look.ground)
        self._draw_top(look)
        if self.shop is not None:
            self.shop.draw(look, dt)
        else:
            self._draw_tiles(look)
            self._draw_buttons(look)
        self._draw_hints(look)
        if self.keys is not None:
            self.keys.draw(pen, look, self.glow(look), dt)
        elif self.panel is not None:
            if self.panel.update:
                self.panel.update(self.panel)
            if self.panel is not None:      # what it is about may have gone just now, and then it closes
                self._draw_panel(look, self.panel)
        if self.door is not None and self.door.visible:
            self._draw_door(look)
        elif self.news[1] > 0 and self.keys is None and (self.panel is None or not self.panel.tells):
            self._draw_news(look)
        self._draw_pointer(look)
        if self.leaving is not None:
            self._leave(dt)
        dark = max(1 - ease(self.shown), ease(min(1.0, max(0.0, self.saving) / 2)))
        if dark > 0:
            pen.rect(0, 0, W, H, (0, 0, 0), dark)

    def _draw_saver(self, seconds):
        """Light wanders over a black picture (see saver.py), and the time with it."""
        pen = self.pen
        pen.begin((0, 0, 0))
        light = min(1.0, seconds / 3, max(0.0, (REST - seconds) / 3))
        if light <= 0:
            return
        if self.saver is None:
            self.saver = Saver(pen)
        self.saver.draw(seconds, light)
        text = self.clock()
        if text:
            pen.text(text, W / 2 + 400 * math.sin(seconds * 0.031), H / 2 + 250 * math.sin(seconds * 0.047 + 1), 60, (150, 150, 156), alpha=light)

    def _leave(self, dt):
        """The tile grows until it covers everything, and gets dark."""
        self.leaving[1] += dt
        app, seconds = self.leaving
        t = ease(min(1.0, seconds / GROW))
        if app in self.apps:
            number = self.apps.index(app)
            side = SIDE + (W * 1.12 - SIDE) * t
            self._tile(number, self._tile_x(number) + (W / 2 - self._tile_x(number)) * t, ROW + (H / 2 - ROW) * t, side)
        self.pen.rect(0, 0, W, H, (0, 0, 0), ease(min(1.0, max(0.0, seconds - GROW * 0.35) / (GROW * 0.65))))
        if seconds > GROW + 0.05:
            self.result = "start", app

    def wait(self, dt):
        """Draw the picture of the app that is loading, with three dots that say that something happens."""
        self.leaving[1] += dt
        app, seconds = self.leaving
        pen, there = self.pen, ease(min(1.0, max(0.0, seconds - GROW - 0.2) / 0.4))
        pen.begin((0, 0, 0))
        if app in self.apps:
            self._tile(self.apps.index(app), W / 2, H / 2 - 30, SIDE, there)
        for number in range(3):
            light = 0.25 + 0.75 * max(0.0, math.sin(seconds * 4 - number * 0.8))
            pen.plate(W / 2 + (number - 1) * 30, H / 2 + SIDE / 2 + 34, 12, 12, 6, (255, 255, 255), there * light)

    def glow(self, look):
        """The four colors of the frame around what is chosen. They wander around it."""
        a, b = look.ring
        shares = [0.5 + 0.5 * math.sin(self.time * 2.6 + turn * math.pi / 2) for turn in (0, 1, 3, 2)]
        return [tuple(p + (q - p) * share for p, q in zip(a, b, strict=True)) for share in shares]

    def clock(self):
        """What time it is, as people write it. The system is only asked for it once in a second."""
        key = self.known_time, int(self.time)
        if self._told_time[0] != key:
            now = self.known_time()
            self._told_time = key, f"{now[0] % 12 or 12}:{now[1]:02} {'AM' if now[0] < 12 else 'PM'}" if now else ""
        return self._told_time[1]

    def _behind(self, x):
        """Whether a tall panel reaches this place at the top. Half a symbol above its edge would look broken."""
        if self.panel is None or self.keys is not None:
            return False
        width, height = self._size(self.panel)
        return (H - height) / 2 < 84 and abs(x - W / 2) < width / 2 + 24

    def _draw_top(self, look):
        pen, places = self.pen, self.corner.places()
        if not self._behind(places[0][1]):
            pen.text(self.clock(), W - 60, 58, 28, look.text, align=1.0)
            self.corner.draw(look, places, self.row == CORNER_ROW and self.panel is None and self.shop is None and self.keys is None)
        for number in range(min(4, len(self.pads.pads)) if self.shop is None and not self._behind(84) else 0):
            x = 84 + number * 62
            pen.plate(x, 58, 48, 48, 24, look.accent)
            pen.draw(self.icons["pad"], x, 58, 32, 32, color=look.ground)

    def _draw_tiles(self, look):
        pen, radius = self.pen, SIDE * CORNER
        slots = max(len(self.apps), math.ceil((W + self.scroll) / (SIDE + GAP)))
        for number in range(slots):
            x = self._tile_x(number)
            if not -SIDE < x < W + SIDE:
                continue
            if number < len(self.apps):
                if number == self.at and self.row == TILES and self.panel is None:
                    pen.ring(x, ROW, SIDE + 10, SIDE + 10, radius + 5, self.glow(look))
                self._tile(number, x, ROW, SIDE)
            else:
                pen.plate(x, ROW, SIDE, SIDE, radius, look.shade, 0.045)
        if not self.apps:
            pen.text("No apps yet", W / 2, ROW - 18, 34, look.text, bold=True)
            pen.text("There are some in the Pi Store." if self.store is not None else "Put a folder with a pi-home.json into your home folder.", W / 2, ROW + 28, 24, look.soft)
        elif self.row == TILES and not (self.door is not None and self.door.visible):   # the code is there
            app, x = self.apps[self.at], self._tile_x(self.at)
            half = pen.width(app.name, 30, bold=True) / 2
            x = min(W - EDGE + 20 - half, max(EDGE - 20 + half, x))
            pen.text(app.name, x, ROW - SIDE / 2 - 42, 30, look.accent, bold=True)

    def _draw_buttons(self, look):
        pen = self.pen
        for number, (label, icon, color, _) in enumerate(self.buttons):
            x, chosen = self._round_x(number), self.row == BUTTONS and number == self.button and self.panel is None
            pen.plate(x, ROUND_Y + 3, ROUND + 2, ROUND + 2, 50, (0, 0, 0), 0.10)
            if chosen:
                pen.ring(x, ROUND_Y, ROUND + 6, ROUND + 6, ROUND / 2 + 3, self.glow(look), thick=5.0, glow=10.0)
            pen.plate(x, ROUND_Y, ROUND, ROUND, ROUND / 2, look.panel)
            pen.draw(self.icons[icon], x, ROUND_Y, 44, 44, color=color)
            if icon == "bag":
                self._draw_badge(look, x)
            if chosen:
                pen.text(label, x, ROUND_Y + 72 if icon == "bag" and self.store.now.waiting else ROUND_Y + 62, 22, look.accent, bold=True)

    def _draw_badge(self, look, x):
        """At the button of the store: how far a download is, or how many updates there are."""
        pen, now = self.pen, self.store.now
        if now.waiting:
            pen.plate(x, ROUND_Y + 52, 64, 8, 4, look.key)
            long = max(8, 64 * now.share) if now.share >= 0 else 16
            pen.plate(x - 32 + long / 2 if now.share >= 0 else x + 24 * math.sin(self.time * 3), ROUND_Y + 52, long, 8, 4, ORANGE)
        elif now.updates:
            pen.plate(x + 29, ROUND_Y - 29, 30, 30, 15, ORANGE)
            pen.text(str(len(now.updates)), x + 29, ROUND_Y - 30, 19, WHITE, bold=True)

    def _draw_hints(self, look):
        pen, (ok, back, home) = self.pen, self.pads.names
        pen.rect(34, 640, W - 68, 1, look.text, 0.35)
        app = self.apps[self.at] if self.apps and self.row == TILES and self.shop is None else None
        low = (H + self._size(self.panel)[1]) / 2 if self.panel is not None and self.keys is None else 0       # where the panel ends. If it lies on some of the words, half a word beside it would look broken
        if app and low <= 660:
            pen.text(app.about, 60, 680, 22, look.soft, align=0.0, fit=520)
        x = W - 60
        if self.keys is not None:
            hints = [(ok, "Choose"), (back, "Back"), *zip(self.pads.extra, ("Delete", "Capitals", "Done"), strict=False)]
        elif self.panel is not None:
            hints = [(ok, "OK"), (back, "Back")]
        elif self.shop is not None:
            hints = [(ok, "OK" if self.shop.open else "More about it" if self.shop.offers else "Try again"), (back, "Back")]
        else:
            hints = [(ok, "Start" if self.row == TILES else "OK")] + ([(home, "Hold in an app to come home")] if app else [])
        wall = W / 2 + self._size(self.panel)[0] / 2 + 12 if low > 664 else 0       # the signs begin at 664
        for name, what in hints:
            x -= pen.width(what, 22)
            if x - pen.width(name, 19, bold=True) - 32 < wall:
                break
            pen.text(what, x, 680, 22, look.text, align=0.0)
            wide = max(32, pen.width(name, 19, bold=True) + 22)
            x -= wide + 10
            pen.plate(x + wide / 2, 680, wide, 32, 16, look.text)
            pen.text(name, x + wide / 2, 679, 19, look.ground, bold=True)
            x -= 34

    def _draw_panel(self, look, panel):
        pen, rows, (width, height) = self.pen, self._rows(panel), self._size(panel)
        top = H / 2 - height / 2
        pen.rect(0, 0, W, H, (0, 0, 0), 0.45)
        pen.plate(W / 2, H / 2, width, height, 26, look.panel)
        pen.text(panel.title, W / 2, top + 52, 30, look.text, bold=True, fit=width - 60)
        for number, line in enumerate(panel.lines):
            pen.text(line, W / 2, top + (462 if panel.codes else 102) + number * 38, 23, look.soft, fit=width - 60)
        for number, ((heading, _, below), image) in enumerate(zip(panel.codes, panel.images, strict=True)):
            x = W / 2 + (number - (len(panel.codes) - 1) / 2) * (420 if len(panel.codes) < 3 else 372)
            pen.text(heading, x, top + 110, 23, look.soft, fit=356)
            pen.plate(x, top + 262, 256, 256, 14, (255, 255, 255))
            if image is not None:
                pen.draw(image, x, top + 262, 236, 236)
            pen.text(below, x, top + 416, 24, look.text, bold=True, fit=350)
        if len(panel.codes) == 3:   # the first one is for other phones than the two beside it
            pen.rect(W / 2 - 186 - 1, top + 96, 2, 340, look.soft, 0.35)
        if panel.paint:
            panel.paint(look, W / 2 - width / 2 + 28, top + 84 + 40 * len(panel.lines), width - 56)
        for number, (x, y, w, h) in rows:
            self._draw_choice(look, panel.choices[number], number == panel.focus, x, y, w, h)
        self._draw_arrows(look, panel)
        self._draw_signals(look, [(panel.choices[number], x + w / 2 - 24, y) for number, (x, y, w, _) in rows if panel.choices[number].signal is not None])
        for more, y in ((panel.first > 0, rows[0][1][1] - 40), (rows[-1][0] < len(panel.choices) - 1, rows[-1][1][1] + 40)) if not panel.kept else ():
            if more:  # the list goes on
                pen.plate(W / 2, y, 64, 5, 3, look.soft, 0.7)

    def _draw_arrows(self, look, panel):
        """Beside a long list: how far it goes on, and what a finger or a mouse uses for that."""
        arrows, count, seen = self._arrows(panel), len(panel.choices) - panel.kept, panel.most - panel.kept
        for by, x, y in arrows:
            on = panel.first > 0 if by < 0 else panel.first < count - seen
            self.pen.plate(x, y, 48, 60, 14, look.key, 1.0 if on else 0.5)
            self.pen.draw(self.icons["up" if by < 0 else "down"], x, y, 30, 30, color=look.text, alpha=1.0 if on else 0.3)
        if arrows and seen > 2:
            x, low, high = arrows[0][1], arrows[0][2] + 40, arrows[1][2] - 40
            long = max(24, (high - low) * seen / count)
            self.pen.plate(x, (low + high) / 2, 6, high - low, 3, look.soft, 0.25)
            self.pen.plate(x, low + long / 2 + (high - low - long) * panel.first / (count - seen), 6, long, 3, look.soft)

    def _draw_choice(self, look, choice, focus, x, y, w, h):
        pen, left, right = self.pen, x - w / 2 + 24, x + w / 2 - 24
        if focus and choice.act:
            pen.ring(x, y, w, h, 14, self.glow(look), thick=4.0, glow=8.0)
        if choice.act:
            pen.plate(x, y, w, h, 14, look.key)
        if choice.signal is not None:
            right -= 76             # see _draw_signals
        if choice.color is not None:
            pen.rect(left, y - 7, 14, 14, choice.color())
            left += 28
        if choice.mark is not None:
            marked = choice.mark()
            pen.plate(left + 16, y, 32, 32, 8, look.accent if marked else look.soft)
            if marked:
                pen.draw(self.icons["check"], left + 16, y, 26, 26, color=look.panel)
            else:
                pen.plate(left + 16, y, 26, 26, 5, look.key)
            left += 50
        if choice.icon:
            pen.draw(self.icons[choice.icon], left + 16, y, 34, 34, color=look.text)
            left += 50
        value = choice.value() if choice.value else ""
        if not value and choice.signal is None and choice.value is None:
            pen.text(choice.label, x, y - 1, 25, look.text, fit=w - 40)
            return
        if choice.share:
            pen.plate((BAR[0] + BAR[1]) / 2, y, BAR[1] - BAR[0], 10, 5, look.soft, 0.35)
            long = (BAR[1] - BAR[0]) * choice.share()
            if long:
                pen.plate(BAR[0] + long / 2, y, max(10, long), 10, 5, look.accent)
            pen.plate(BAR[0] + long, y, 26, 26, 13, look.accent)
        wide = min(pen.width(value, 25), w * 0.62)
        pen.text(choice.label, left, y - 1, 25, look.text, align=0.0, fit=right - left - wide - 20)
        pen.text(value, right, y - 1, 25, look.accent, align=1.0, fit=w * 0.62)

    def _draw_signals(self, look, places):
        """How well each Wi-Fi is received, and a padlock where it needs a password. ``places``: (choice, right edge, middle). The same pictures come one after the other, so they need only one call."""
        pen = self.pen
        for _, right, y in places:
            pen.draw(self.signs["bars4"], right - 13.5, y, 33, 26, color=look.text, alpha=0.22)
        for choice, right, y in sorted(places, key=lambda place: place[0].signal):
            pen.draw(self.signs[f"bars{arcs(choice.signal) + 1}"], right - 13.5, y, 33, 26, color=self.corner.color(choice.signal))
        for choice, right, y in places:
            if choice.lock:
                pen.draw(self.signs["lock"], right - 52, y - 1.5, 18, 25, color=look.soft)

    def _tell(self, text, about):
        self.news = [text, NEWS if text else 0.0, about]

    def _hear(self, dt):
        """A phone may have changed the network, and perhaps lost its page through that. So the display tells how it went. The store has news as well."""
        now, note = self.net.now, self.store.now.note if self.store is not None else ""
        text, loud = now.busy or now.note, self.sound.note if self.sound is not None else ""
        news = self.sound.news if self.sound is not None else None
        if news is not None:
            self.sound.news = None
            if news or self.news[2] == "display":
                self._tell(news, "display")
        if loud:
            self.sound.note = ""
            if self.panel is None or self.panel.title != "Sound":      # it shows that itself
                self._tell(loud, "sound")
                self.news[1] = 1.5
        if note:
            self.store.forget_note()
            self._tell(note, "store")
        elif text != self.heard:
            self._tell(text, "net")
        elif not now.busy or self.news[2] != "net":
            self.news[1] = max(0.0, self.news[1] - dt)
        self.heard = text
        if self.news[1] > 0:
            self.pads.idle = min(self.pads.idle, 5.0)

    def _draw_news(self, look):
        pen, now, text = self.pen, self.net.now, self.news[0]
        more = f"Phones in the same Wi-Fi open {now.lan[0]}" if self.news[2] == "net" and now.wifi and now.lan and not now.busy and not now.hotspot else ""
        width, height = min(1000, max(pen.width(text, 25), pen.width(more, 22)) + 80), 104 if more else 66
        alpha = min(1.0, self.news[1] * 3)
        pen.plate(W / 2, 22 + height / 2 + 2, width + 8, height + 8, 26, (0, 0, 0), 0.3 * alpha)
        pen.plate(W / 2, 22 + height / 2, width, height, 24, look.panel, alpha)
        pen.text(text, W / 2, 54, 25, look.text, alpha=alpha, fit=width - 60)
        pen.text(more, W / 2, 92, 22, look.accent, alpha=alpha, fit=width - 60)

    def _draw_door(self, look):
        """The code that a phone has to know before it may change the network."""
        pen = self.pen
        pen.plate(W / 2, 74, 548, 124, 26, (0, 0, 0), 0.3)
        pen.plate(W / 2, 72, 540, 116, 24, look.panel)
        pen.text("Type this code on the phone", W / 2, 38, 22, look.soft, fit=500)
        for number, letter in enumerate(self.door.code):
            pen.text(letter, W / 2 + (number - (len(self.door.code) - 1) / 2) * 52, 86, 52, look.accent, bold=True)

    def _draw_pointer(self, look):
        if self.pads.pointing:
            x, y = self.pads.pointer
            self.pen.plate(x, y, 22, 22, 11, look.text, 0.9)
            self.pen.plate(x, y, 14, 14, 7, look.ground, 0.95)

    def close(self):
        self.pads.close()
        self.pen.close()


def wakes(event):
    """Whether somebody does something. A stick that nobody touches trembles."""
    if event.type == pygame.CONTROLLERAXISMOTION:
        return abs(event.value) > 0.3 * FULL
    return event.type != pygame.JOYAXISMOTION or abs(event.value) > 0.3


def rest(seconds):
    """Wait, but not any longer than until somebody does something. Returns what has happened meanwhile."""
    until, events = time.monotonic() + seconds, pygame.event.get()
    while not any(map(wakes, events)) and (left := until - time.monotonic()) > 0:
        time.sleep(min(left, NAP))
        events += pygame.event.get()
    return events


def run(screen, ask=lambda: None, limit=90):
    """Show it until somebody has chosen something. ``ask`` is called for each frame and may choose as well.

    When nobody does anything and nothing moves, only the colors around what is chosen still wander. Half as many
    pictures are enough for that, and leave the Raspberry Pi cooler for the next app.
    """
    clock, began, calm = pygame.time.Clock(), time.monotonic(), 0.0
    while screen.result is None:
        saving, events = screen.saving, []
        if saving < 2 and calm > SETTLED and screen.pads.idle > SETTLED:
            events = rest(began + 1 / RESTING - time.monotonic())
        dt = min(0.2, clock.tick(limit if saving < 2 else 30 if saving < REST + 5 else 8) / 1000)
        began = time.monotonic()
        screen.frame(dt, events + pygame.event.get())
        screen.pen.finish()
        calm = calm + dt if screen.pen.same else 0.0
        ask()
    return screen.result
