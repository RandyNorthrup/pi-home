"""The home screen: a row of apps, a few round buttons, and panels for the rest."""

from dataclasses import dataclass, field
import logging
import math
import zlib

import numpy as np
from PIL import Image as Picture
import pygame

from . import network
from .draw import ASSETS, H, W, Pen, rounded
from .pads import Pads
from .settings import OPTIONS

log = logging.getLogger(__name__)

SIDE, GAP, EDGE, ROW = 276, 20, 92, 312     # of the tiles: size, space between them, at both ends, and height of their middle
CORNER = 0.085                              # radius of their corners, as a share of the size
ROUND, ROUND_Y, APART = 80, 548, 124        # the round buttons
COVER = 384                                 # pixels of a cover
GROW, FADE = 0.5, 0.25                      # seconds until an app has the whole display, and until the home screen is there
REST = 1800                                 # seconds of the screen saver until the display stays black
FLOATING, DIM = 6, 0.42                     # covers in the screen saver, and how bright they are
ICONS = "phone", "gear", "power", "wifi", "pad"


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
    act: object                 # what to do. It returns True if the panel stays
    value: object = None        # a function that says how things are now


@dataclass
class Panel:
    title: str
    choices: list
    lines: tuple = ()
    codes: tuple = ()           # (heading, text of the code, line below it)
    focus: int = 0
    images: list = field(default_factory=list)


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


class Screen:
    """``result`` says what somebody has chosen: ("start", app), ("power", "poweroff" or "reboot") or None."""

    def __init__(self, apps, settings, *, focus="", message="", hidden=False):
        self.apps, self.settings, self.pen, self.pads = apps, settings, Pen(hidden=hidden), Pads()
        self.result, self.panel, self.leaving = None, None, None        # leaving: (app, seconds)
        self.at = next((number for number, app in enumerate(apps) if app.id == focus), 0)
        self.row, self.button = 0 if apps else 1, 0
        self.scroll, self.time, self.shown = self._scroll_to(self.at), 0.0, 0.0
        self.known_time = network.clock
        self.covers = [self.pen.image(rounded(cover(app), CORNER)) for app in apps]
        with Picture.open(ASSETS / "icons.png") as sheet:
            strip = np.asarray(sheet.convert("L"))
        self.icons = {name: self.pen.image(strip[:, n * 128:n * 128 + 128]) for n, name in enumerate(ICONS)}
        self.buttons = (("Phone", "phone", (0, 170, 110), self._phone), ("Settings", "gear", (120, 124, 134), self._settings), ("Power", "power", (222, 66, 58), self._power))
        if message:
            self.panel = Panel("That did not work", [Choice("OK", lambda: False)], (message,))

    # -- panels ---------------------------------------------------------------------
    def _phone(self):
        codes, images = network.codes(), []
        for _, text, _ in codes:
            modules = network.qr(text)
            images.append(self.pen.image(np.dstack([np.where(modules, 0, 255)] * 3 + [np.full(modules.shape, 255)]), smooth=False) if modules is not None else None)
        self.panel = Panel("Choose with a phone", [Choice("Close", lambda: False)], codes=codes, images=images)

    def _settings(self):
        settings = self.settings

        def turn(name):
            def act():
                options = OPTIONS[name]
                settings.change(**{name: options[(options.index(getattr(settings, name)) + 1) % len(options)]})
                return True
            return act

        self.panel = Panel("Settings", [
            Choice("Theme", turn("theme"), lambda: settings.theme.capitalize()),
            Choice("Screen saver after", turn("saver"), lambda: f"{settings.saver} minute{'s' if settings.saver > 1 else ''}"),
            Choice("After power comes back", turn("start"), lambda: "Home screen" if settings.start == "home" else "The app that was on"),
            Choice("Address", lambda: True, network.address),
            Choice("Close", lambda: False),
        ])

    def _power(self):
        def leave(how):
            def act():
                self.result = "power", how
            return act

        self.panel = Panel("Power", [Choice("Turn off", leave("poweroff")), Choice("Restart", leave("reboot")), Choice("Cancel", lambda: False)])

    # -- what people do ----------------------------------------------------------------
    def start(self, app):
        """Leave for an app."""
        if self.leaving is None:
            self.panel = None
            if app in self.apps:
                self.row, self.at = 0, self.apps.index(app)
            self.leaving, self.pads.idle = [app, 0.0], 0.0

    def _obey(self, word):
        if self.panel is not None:
            self._in_panel(word)
        elif word == "ok":
            if self.row == 0:
                self.start(self.apps[self.at])
            else:
                self.buttons[self.button][3]()
        elif word in ("up", "down"):
            self.row = 1 if word == "down" or not self.apps else 0
        elif word in ("left", "right"):
            by = 1 if word == "right" else -1
            if self.row == 0:
                self.at = min(len(self.apps) - 1, max(0, self.at + by))
            else:
                self.button = (self.button + by) % len(self.buttons)

    def _in_panel(self, word):
        panel = self.panel
        if word == "back":
            self.panel = None
        elif word in ("up", "down"):
            panel.focus = (panel.focus + (1 if word == "down" else -1)) % len(panel.choices)
        elif word == "ok" and not panel.choices[panel.focus].act():
            self.panel = None

    def _point(self, click):
        """What the mouse points at gets the focus, and a click chooses it."""
        if self.pads.pointer is None:
            return
        x, y = self.pads.pointer
        if self.panel is not None:
            for number, (cx, cy, w, h) in enumerate(self._rows(self.panel)):
                if abs(x - cx) < w / 2 and abs(y - cy) < h / 2:
                    self.panel.focus = number
                    if click:
                        self._in_panel("ok")
                    return
            return
        for number in range(len(self.apps)):
            if abs(x - self._tile_x(number)) < SIDE / 2 and abs(y - ROW) < SIDE / 2:
                self.row, self.at = 0, number
                if click:
                    self._obey("ok")
                return
        for number in range(len(self.buttons)):
            if math.hypot(x - self._round_x(number), y - ROUND_Y) < ROUND / 2 + 6:
                self.row, self.button = 1, number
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
        return (900 if panel.codes else 640), 118 + 70 * len(panel.choices) + 40 * len(panel.lines) + (372 if panel.codes else 0)

    def _rows(self, panel):
        """Middle and size of the rows with choices."""
        width, height = self._size(panel)
        first = H / 2 + height / 2 - 24 - 70 * len(panel.choices) + 35
        return [(W / 2, first + number * 70, width - 56, 60) for number in range(len(panel.choices))]

    # -- frames ---------------------------------------------------------------------------
    @property
    def saving(self):
        """For how many seconds the screen saver has been on. Below zero: it is not on."""
        return self.pads.idle - self.settings.saver * 60 if self.leaving is None else -1.0

    def frame(self, dt, events=()):
        """Draw one. The caller finishes it with ``pen.finish()``."""
        asleep = self.saving > 0
        for event in events:
            self.pads.handle(event)
        self.pads.update(dt)
        words, click = self.pads.take()
        if self.leaving is None and not asleep:  # what wakes the display does nothing else
            for word in words:
                self._obey(word)
            if click or self.pads.idle == 0 or self.pads.pointer and self.pads.idle < 0.05:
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
        self._draw_tiles(look)
        self._draw_buttons(look)
        self._draw_hints(look)
        if self.panel is not None:
            self._draw_panel(look, self.panel)
        self._draw_pointer(look)
        if self.leaving is not None:
            self._leave(dt)
        dark = max(1 - ease(self.shown), ease(min(1.0, max(0.0, self.saving) / 2)))
        if dark > 0:
            pen.rect(0, 0, W, H, (0, 0, 0), dark)

    def _draw_saver(self, seconds):
        """Covers float upward in the dark, and the time wanders about. Nothing stays in its place, and most of the picture is black.

        A bright picture that never changes is bad for projectors and displays.
        """
        pen = self.pen
        pen.begin((0, 0, 0))
        light = min(1.0, seconds / 3, max(0.0, (REST - seconds) / 3))
        if light <= 0:
            return
        for number in range(FLOATING if self.apps else 0):
            share = number * 0.618 % 1
            side, lane = 110 + 70 * share, (number * 5 % FLOATING + 0.5) / FLOATING
            way = H + 2 * side
            rounds, y = divmod(seconds * (13 + 9 * share) + way * (number + 0.5) / FLOATING, way)
            x = lane * W + 60 * math.sin(seconds * 0.09 + number * 2)
            pen.draw(self.covers[(number + int(rounds)) % len(self.apps)], x, H + side - y, side, side, alpha=DIM * light)
        text = self._clock()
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
            self.pen.draw(self.covers[number], self._tile_x(number) + (W / 2 - self._tile_x(number)) * t, ROW + (H / 2 - ROW) * t, side, side)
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
            pen.draw(self.covers[self.apps.index(app)], W / 2, H / 2 - 30, SIDE, SIDE, alpha=there)
        for number in range(3):
            light = 0.25 + 0.75 * max(0.0, math.sin(seconds * 4 - number * 0.8))
            pen.plate(W / 2 + (number - 1) * 30, H / 2 + SIDE / 2 + 34, 12, 12, 6, (255, 255, 255), there * light)

    def _glow(self, look):
        """The four colors of the frame around what is chosen. They wander around it."""
        a, b = look.ring
        shares = [0.5 + 0.5 * math.sin(self.time * 2.6 + turn * math.pi / 2) for turn in (0, 1, 3, 2)]
        return [tuple(p + (q - p) * share for p, q in zip(a, b, strict=True)) for share in shares]

    def _clock(self):
        now = self.known_time()
        return f"{now[0] % 12 or 12}:{now[1]:02} {'AM' if now[0] < 12 else 'PM'}" if now else ""

    def _draw_top(self, look):
        pen, text = self.pen, self._clock()
        x = W - 60
        if text:
            pen.text(text, x, 58, 28, look.text, align=1.0)
            x -= pen.width(text, 28) + 34
        if network.hotspot():
            pen.draw(self.icons["wifi"], x - 4, 57, 38, 38, color=look.text)
        for number in range(min(4, len(self.pads.pads))):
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
                if number == self.at and self.row == 0 and self.panel is None:
                    pen.ring(x, ROW, SIDE + 10, SIDE + 10, radius + 5, self._glow(look))
                pen.draw(self.covers[number], x, ROW, SIDE, SIDE)
            else:
                pen.plate(x, ROW, SIDE, SIDE, radius, look.shade, 0.045)
        if not self.apps:
            pen.text("No apps yet", W / 2, ROW - 18, 34, look.text, bold=True)
            pen.text("Put a folder with a pi-home.json into your home folder.", W / 2, ROW + 28, 24, look.soft)
        elif self.row == 0:
            app, x = self.apps[self.at], self._tile_x(self.at)
            half = pen.width(app.name, 30, bold=True) / 2
            x = min(W - EDGE + 20 - half, max(EDGE - 20 + half, x))
            pen.text(app.name, x, ROW - SIDE / 2 - 42, 30, look.accent, bold=True)

    def _draw_buttons(self, look):
        pen = self.pen
        for number, (label, icon, color, _) in enumerate(self.buttons):
            x, chosen = self._round_x(number), self.row == 1 and number == self.button and self.panel is None
            pen.plate(x, ROUND_Y + 3, ROUND + 2, ROUND + 2, 50, (0, 0, 0), 0.10)
            if chosen:
                pen.ring(x, ROUND_Y, ROUND + 6, ROUND + 6, ROUND / 2 + 3, self._glow(look), thick=5.0, glow=10.0)
            pen.plate(x, ROUND_Y, ROUND, ROUND, ROUND / 2, look.panel)
            pen.draw(self.icons[icon], x, ROUND_Y, 44, 44, color=color)
            if chosen:
                pen.text(label, x, ROUND_Y + 62, 22, look.accent, bold=True)

    def _draw_hints(self, look):
        pen, (ok, back, home) = self.pen, self.pads.names
        pen.rect(34, 640, W - 68, 1, look.text, 0.35)
        app = self.apps[self.at] if self.apps and self.row == 0 else None
        if app:
            pen.text(app.about, 60, 680, 22, look.soft, align=0.0, fit=520)
        x = W - 60
        hints = [(ok, "OK"), (back, "Back")] if self.panel is not None else [(ok, "Start" if self.row == 0 else "OK")] + ([(home, "Hold in an app to come home")] if app else [])
        for name, what in hints:
            x -= pen.width(what, 22)
            pen.text(what, x, 680, 22, look.text, align=0.0)
            wide = max(32, pen.width(name, 19, bold=True) + 22)
            x -= wide + 10
            pen.plate(x + wide / 2, 680, wide, 32, 16, look.text)
            pen.text(name, x + wide / 2, 679, 19, look.ground, bold=True)
            x -= 34

    def _draw_panel(self, look, panel):
        pen, (width, height) = self.pen, self._size(panel)
        top = H / 2 - height / 2
        pen.rect(0, 0, W, H, (0, 0, 0), 0.45)
        pen.plate(W / 2, H / 2, width, height, 26, look.panel)
        pen.text(panel.title, W / 2, top + 52, 30, look.text, bold=True)
        for number, line in enumerate(panel.lines):
            pen.text(line, W / 2, top + 106 + number * 40, 23, look.soft, fit=width - 60)
        for number, ((heading, _, below), image) in enumerate(zip(panel.codes, panel.images, strict=True)):
            x = W / 2 + (number - (len(panel.codes) - 1) / 2) * 420
            pen.text(heading, x, top + 110, 23, look.soft)
            pen.plate(x, top + 262, 256, 256, 14, (255, 255, 255))
            if image is not None:
                pen.draw(image, x, top + 262, 236, 236)
            pen.text(below, x, top + 416, 24, look.text, bold=True, fit=400)
        for number, ((x, y, w, h), choice) in enumerate(zip(self._rows(panel), panel.choices, strict=True)):
            if number == panel.focus:
                pen.ring(x, y, w, h, 14, self._glow(look), thick=4.0, glow=8.0)
            pen.plate(x, y, w, h, 14, look.key)
            if choice.value is None:
                pen.text(choice.label, x, y - 1, 25, look.text)
            else:
                pen.text(choice.label, x - w / 2 + 24, y - 1, 25, look.text, align=0.0)
                pen.text(choice.value(), x + w / 2 - 24, y - 1, 25, look.accent, align=1.0, fit=w / 2)

    def _draw_pointer(self, look):
        if self.pads.pointer and self.pads.idle < 3:
            x, y = self.pads.pointer
            self.pen.plate(x, y, 22, 22, 11, look.text, 0.9)
            self.pen.plate(x, y, 14, 14, 7, look.ground, 0.95)

    def close(self):
        self.pads.close()
        self.pen.close()


def run(screen, ask=lambda: None, limit=90):
    """Show it until somebody has chosen something. ``ask`` is called for each frame and may choose as well."""
    clock = pygame.time.Clock()
    while screen.result is None:
        saving = screen.saving
        dt = min(0.2, clock.tick(limit if saving < 2 else 30 if saving < REST + 5 else 8) / 1000)
        screen.frame(dt, pygame.event.get())
        screen.pen.finish()
        ask()
    return screen.result
