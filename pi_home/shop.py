"""The page of the Pi Store, and the panels in the settings that update and uninstall apps."""

import logging
import time

import numpy as np
from PIL import Image as Picture

from .draw import W, rounded
from .files import words as amount
from .store import SELF, cover_file, farewell, kept, losses, places

log = logging.getLogger(__name__)

LEFT, TOP, WIDE, HIGH, GAP = 60, 112, 560, 196, 40  # of the cards
ALL = "Update everything"
LINE = HIGH + 24                                    # from one row of cards to the next
COVER, LARGE, CORNER, PIXELS = 148, 400, 0.085, 384
TEXT = LEFT + LARGE + 50                            # where the words about an app begin
BUTTON_Y, BUTTON_H = 584, 60
ORANGE, WHITE = (240, 104, 12), (255, 255, 255)
SPEED = 12


def megabytes(size):
    return f"{size / 1e9:.1f} GB" if size >= 1e9 else f"{max(1, round(size / 1e6))} MB"


def day(seconds):
    try:
        then = time.localtime(seconds)
    except (OverflowError, OSError, ValueError):    # what a system with 32 bits does not know
        return "another time"
    return f"{time.strftime('%B', then)} {then.tm_mday}, {then.tm_year}"


def percent(share):
    return f"{int(share * 100)} %" if share >= 0 else ""


class Shop:
    """All apps as cards. ``open`` is the one that somebody reads about."""

    def __init__(self, screen):
        self.screen, self.at, self.button, self.scroll = screen, 0, 0, 0.0
        self.open, self.pictures = None, {}
        screen.store.look()

    @property
    def now(self):
        return self.screen.store.now

    @property
    def offers(self):
        return [offer for offer in self.now.offers if offer.id != SELF]

    def chosen(self):
        offers = self.offers
        if self.open is not None:   # it stays the same one, also if the list changes
            self.at = next((at for at, offer in enumerate(offers) if offer.id == self.open), self.at)
            if self.at >= len(offers) or offers[self.at].id != self.open:
                self._close()
        self.at = min(self.at, max(0, len(offers) - 1))
        return offers[self.at] if offers else None

    # -- what people do --------------------------------------------------------------------
    def buttons(self, offer):
        """(label, what it does) below an app."""
        now, screen = self.now, self.screen
        mine, back = now.mine.get(offer.id), ("Back", self._close)
        if offer.id in now.waiting:
            return [back]
        cost = now.costs.get(offer.id)
        room = ("Make room", screen.storing.from_corner) if cost is not None and cost.lacking and screen.storage is not None else None
        if mine is None:
            return [room or ("Get", lambda: screen.store.get(offer.id)), back]
        found = [room or ("Update", lambda: screen.store.get(offer.id))] if offer.id in now.updates else []
        app = next((app for app in screen.apps if app.id == offer.id), None)
        if app is not None:
            found.append(("Start", lambda: screen.start(app)))
        return [*found, ("Uninstall", lambda: screen.care.uninstall(offer.id, from_shop=True)), back]

    def _close(self):
        self.open, self.button = None, 0

    def obey(self, word):
        """Returns False when somebody leaves the store."""
        offer = self.chosen()
        if self.open is not None and offer is not None:
            buttons = self.buttons(offer)
            self.button = min(self.button, len(buttons) - 1)
            if word == "back":
                self._close()
            elif word in ("left", "right"):
                self.button = min(len(buttons) - 1, max(0, self.button + (1 if word == "right" else -1)))
            elif word == "ok":
                act = buttons[self.button][1]
                self.button = 0
                act()
            return True
        if word == "back":
            return False
        if offer is None:
            if word == "ok":
                self.screen.store.look(now=True)
            return True
        last = len(self.offers) - 1
        if word == "ok":
            self.open, self.button = offer.id, 0
        elif word in ("left", "right"):
            self.at = min(last, max(0, self.at + (1 if word == "right" else -1)))
        elif word == "up" and self.at > 1:
            self.at -= 2
        elif word == "down" and self.at // 2 < last // 2:
            self.at = min(last, self.at + 2)
        return True

    def point(self, x, y, click):
        """What is below the mouse gets the focus. Returns the word that a click means."""
        if abs(x - 84) < 28 and abs(y - 58) < 28:
            return "back" if click else None
        if self.open is not None:
            offer = self.chosen()
            for number, (_, left, wide) in enumerate(self._places(offer) if offer else ()):
                if left < x < left + wide and abs(y - BUTTON_Y) < BUTTON_H / 2:
                    self.button = number
                    return "ok" if click else None
            return None
        for number in range(len(self.offers)):
            cx, cy = self._card(number)
            if abs(x - cx) < WIDE / 2 and abs(y - cy) < HIGH / 2:
                self.at = number
                return "ok" if click else None
        return None

    # -- how it looks --------------------------------------------------------------------------
    def _card(self, number):
        """The middle of a card."""
        return LEFT + WIDE / 2 + number % 2 * (WIDE + GAP), TOP + HIGH / 2 + number // 2 * LINE - self.scroll

    def _places(self, offer):
        """(label, left edge, width) of the buttons."""
        left, found = TEXT, []
        for label, _ in self.buttons(offer):
            wide = max(130, self.screen.pen.width(label, 25, bold=True) + 56)
            found.append((label, left, wide))
            left += wide + 18
        return found

    def _picture(self, offer):
        """The cover, or None while it is not here yet."""
        screen = self.screen
        file = cover_file(offer)
        if file.name not in self.pictures and file.exists():
            try:
                with Picture.open(file) as picture:
                    pixels = np.asarray(picture.convert("RGB").resize((PIXELS, PIXELS), Picture.Resampling.LANCZOS))
                self.pictures[file.name] = screen.pen.image(rounded(pixels, CORNER))
            except (OSError, ValueError, Picture.DecompressionBombError) as error:
                log.warning("cannot read the picture of %s: %s", offer.name, error)
                self.pictures[file.name] = None
        found = self.pictures.get(file.name)
        if found is None:  # an app that is here has brought its own
            found = next((picture for app, picture in zip(screen.apps, screen.covers, strict=True) if app.id == offer.id), None)
        return found

    def _state(self, offer):
        """(what to say about an app, how: "get", "update", "busy" or "")."""
        now, mine = self.now, self.now.mine.get(offer.id)
        if offer.id in now.waiting:
            return (now.doing or "One moment", "busy") if now.waiting[0] == offer.id else ("Waiting for its turn", "busy")
        if mine is None:
            return "Get", "get"
        return ("Update", "update") if offer.id in now.updates else ("Installed", "")

    def draw(self, look, dt):
        pen, offers = self.screen.pen, self.offers
        pen.plate(84, 58, 52, 52, 26, look.panel)
        pen.draw(self.screen.icons["back"], 82, 58, 30, 30, color=look.text)
        pen.draw(self.screen.icons["bag"], 146, 56, 46, 46, color=ORANGE)
        pen.text("Pi Store", 180, 57, 34, look.text, align=0.0, bold=True)
        offer = self.chosen()
        if offer is None:
            looking = self.now.looking
            pen.text("One moment" if looking else "The Pi Store is out of reach", W / 2, 330, 34, look.text, bold=True)
            pen.text("The list of apps is on its way." if looking else "Settings, Network brings this Raspberry Pi into the internet.", W / 2, 378, 24, look.soft)
        elif self.open is not None:
            self._draw_one(look, offer)
        else:
            rows = (len(offers) + 1) // 2
            goal = min(max(0, self.at // 2 - 1), max(0, rows - 2)) * LINE
            self.scroll += (goal - self.scroll) * min(1.0, dt * SPEED)
            for number, one in enumerate(offers):
                self._draw_card(look, one, number)

    def _draw_card(self, look, offer, number):
        pen, (x, y) = self.screen.pen, self._card(number)
        above, below = y - HIGH / 2 < 90, y + HIGH / 2 > 632
        light = 1.0 if not above and not below else max(0.0, 1 - (max(90 - y + HIGH / 2, y + HIGH / 2 - 632)) / 110)
        if light <= 0:
            return
        if number == self.at and self.screen.panel is None:
            pen.ring(x, y, WIDE, HIGH, 24, self.screen.glow(look), light)
        pen.plate(x, y, WIDE, HIGH, 24, look.panel, light)
        self._draw_picture(look, offer, x - WIDE / 2 + 24 + COVER / 2, y, COVER, light)
        left, wide = x - WIDE / 2 + 24 + COVER + 26, WIDE - COVER - 74
        pen.text(offer.name, left, y - 56, 29, look.text, align=0.0, bold=True, alpha=light, fit=wide)
        for row, line in enumerate(pen.lines(offer.about, 21, wide, most=2)):
            pen.text(line, left, y - 19 + row * 28, 21, look.soft, align=0.0, alpha=light)
        words, how = self._state(offer)
        if how == "busy":
            self._draw_bar(look, left, y + 60, wide, light)
        elif how:
            across = pen.width(words, 21, bold=True) + 44
            pen.plate(left + across / 2, y + 58, across, 38, 19, ORANGE if how == "update" else look.accent, light)
            pen.text(words, left + across / 2, y + 57, 21, WHITE if how == "update" else look.panel, bold=True, alpha=light)
        else:
            pen.text(words, left, y + 57, 21, look.accent, align=0.0, bold=True, alpha=light)

    def _draw_picture(self, look, offer, x, y, side, light=1.0):
        picture = self._picture(offer)
        if picture is None:
            self.screen.pen.plate(x, y, side, side, side * CORNER, look.key, light)
            self.screen.pen.draw(self.screen.icons["bag"], x, y, side * 0.4, side * 0.4, color=look.soft, alpha=light * 0.6)
        else:
            self.screen.pen.draw(picture, x, y, side, side, alpha=light)

    def _draw_bar(self, look, left, y, wide, light=1.0):
        """How far the download is. Something moves even if nobody knows that."""
        pen, share = self.screen.pen, self.now.share
        pen.plate(left + wide / 2, y, wide, 12, 6, look.key, light)
        if share >= 0:
            long = max(12, wide * share)
            pen.plate(left + long / 2, y, long, 12, 6, look.accent, light)
        else:
            at = (self.screen.time * 0.6) % 2
            at = at if at < 1 else 2 - at
            pen.plate(left + 45 + (wide - 90) * at * at * (3 - 2 * at), y, 90, 12, 6, look.accent, light)

    def _draw_one(self, look, offer):
        pen, wide, mine = self.screen.pen, W - TEXT - LEFT, self.now.mine.get(offer.id)
        self._draw_picture(look, offer, LEFT + LARGE / 2, 130 + LARGE / 2, LARGE)
        pen.text(offer.name, TEXT, 158, 46, look.text, align=0.0, bold=True, fit=wide)
        facts = [f"Version {offer.version}", *([megabytes(offer.size)] if offer.size else [])]
        if mine is not None and offer.id in self.now.updates:
            facts.append(f"{mine.version or 'an older one'} is installed")
        pen.text("  \N{MIDDLE DOT}  ".join(facts), TEXT, 212, 22, look.soft, align=0.0, fit=wide)
        y = 262
        for line in pen.lines(offer.more or offer.about, 24, wide, most=5):
            pen.text(line, TEXT, y, 24, look.text, align=0.0)
            y += 36
        y += 10
        for line in pen.lines(f"Good to have: {offer.needs}", 21, wide, most=2) if offer.needs else ():
            pen.text(line, TEXT, y, 21, look.soft, align=0.0)
            y += 30
        words, how = self._state(offer)
        if how == "busy":
            share = percent(self.now.share)
            pen.text(words, TEXT, 496, 22, look.text, align=0.0, fit=wide - 90)
            pen.text(share, TEXT + wide, 496, 22, look.accent, align=1.0, bold=True)
            self._draw_bar(look, TEXT, 526, wide)
        elif how in ("get", "update"):
            self.screen.store.weigh(offer.id)       # what is known already stays for a while
            cost = self.now.costs.get(offer.id)
            said = "Looking how much room it takes" + "." * (1 + int(self.screen.time * 2) % 3) if cost is None else cost.shortage(offer.name) if cost.lacking else cost.words()
            loud = cost is not None and cost.lacking > 0
            for number, line in enumerate(pen.lines(said, 20, wide, bold=loud, most=2)):
                pen.text(line, TEXT, 502 + number * 25, 20, look.text if loud else look.soft, align=0.0, bold=loud)
        places = self._places(offer)
        self.button = min(self.button, len(places) - 1)
        for number, (label, left, across) in enumerate(places):
            main = label in ("Get", "Update", "Start", "Make room") and number == 0
            if number == self.button and self.screen.panel is None:
                pen.ring(left + across / 2, BUTTON_Y, across, BUTTON_H, 18, self.screen.glow(look), thick=5.0, glow=10.0)
            pen.plate(left + across / 2, BUTTON_Y, across, BUTTON_H, 18, (ORANGE if label == "Update" else look.accent) if main else look.panel)
            pen.text(label, left + across / 2, BUTTON_Y - 1, 25, (WHITE if label == "Update" else look.panel) if main else look.text, bold=True)


class Care:
    """In the settings: what is installed, with its versions."""

    def __init__(self, screen, panel, choice):
        self.screen, self.panel, self.choice = screen, panel, choice

    @property
    def now(self):
        return self.screen.store.now

    def short(self):
        """For the row in the settings."""
        now = self.now
        if now.waiting:
            return "Busy"
        count, costs = len(now.updates), [now.costs[number] for number in now.updates if number in now.costs]
        size = f", up to {amount(sum(cost.download for cost in costs))}" if count and len(costs) == count else ""
        return f"{count} update{'s' if count > 1 else ''}{size}" if count else f"{len(now.mine) - (SELF in now.mine)} installed"

    def _how(self, number):
        """The version of an app, or what happens to it."""
        now = self.now
        mine, offer = now.mine.get(number), now.offer(number)
        if number in now.waiting:
            return (percent(now.share) or "One moment") if now.waiting[0] == number and now.doing else "Waiting"
        if mine is None:
            return "Uninstalled"
        if number in now.updates:
            return f"Update to {offer.version}"
        if mine.version:
            return mine.version
        if mine.kind == "own":
            return "Own copy"
        return offer.version if offer is not None and offer.commit == mine.commit else f"Of {day(mine.date)}"

    def _line(self):
        """What happens, or how the last thing went."""
        now, news = self.now, self.screen.news
        if now.doing:
            return f"{now.doing} {percent(now.share)}".strip()
        return news[0] if news[2] == "store" and news[1] > 0 else ""

    def _open(self, *words, **more):
        self.screen.panel = self.panel(*words, width=800, tells=True, **more)
        self.screen.panel.update(self.screen.panel)
        return True

    def show(self, focus=0):
        def rows():
            now = self.now
            found = []
            if now.updates and not now.waiting:
                found.append(self.choice(ALL, self._all, lambda: self.short()))
            elif set(now.updates) & set(now.waiting):       # stays where it is, so that one press too many does not open the app below it
                found.append(self.choice(ALL, lambda: True, lambda: "Under way"))
            if now.lacking and self.screen.storage is not None:
                found.insert(0, self.choice("Make room", self.screen.storing.from_settings, lambda: f"{amount(self.now.lacking)} are missing"))
            for number, mine in sorted(now.mine.items(), key=lambda item: (item[0] == SELF, item[1].name.lower())):
                found.append(self.choice(mine.name, lambda number=number: self.one(number), lambda number=number: self._how(number)))
            return [*found, self.choice("Look for updates", self._look, self._checked), self.choice("Back", self._to_settings)]

        def update(panel):
            now, line = self.now, self._line()
            panel.lines = (line,) if line else ()
            self.screen.store.weigh(*now.updates)
            seen = tuple(now.mine), now.updates, bool(now.waiting), now.lacking
            if seen != update.seen:
                update.seen, label = seen, panel.choices[panel.focus].label
                panel.choices = rows()
                label = "Look for updates" if label == ALL and not now.updates else label
                panel.focus = next((at for at, choice in enumerate(panel.choices) if choice.label == label), 0)

        self.screen.store.look()
        update.seen = tuple(self.now.mine), self.now.updates, bool(self.now.waiting), self.now.lacking
        return self._open("Apps", rows(), back=self._to_settings, update=update, focus=focus)

    def _to_settings(self):
        self.screen.settings_panel("Apps")
        return True

    def _look(self):
        self.screen.store.look(now=True)
        return True

    def _checked(self):
        now = self.now
        if now.looking:
            return "Looking" + "." * (1 + int(self.screen.time * 2) % 3)
        return "" if now.updates or not now.checked else "All are the newest" if not now.failed else "Not known right now"

    def _all(self):
        self.screen.store.get(*sorted(self.now.updates, key=lambda number: number == SELF))  # itself last, because it starts again afterwards
        return True

    def one(self, number):
        now = self.now
        mine, offer = now.mine.get(number), now.offer(number)
        if mine is None:
            return True

        def get():
            self.screen.store.get(number)
            return self.show()

        def update(panel):
            cost = self.now.costs.get(number)
            if number in self.now.updates:
                self.screen.store.weigh(number)
                panel.lines = (version, *(self.screen.pen.lines(cost.shortage(mine.name) if cost.lacking else cost.words(), 23, 720) if cost is not None else ()))

        choices = []
        if number in now.updates:
            choices.append(self.choice(f"Update to {offer.version}", get))
        if number != SELF and number not in now.waiting:
            choices.append(self.choice("Uninstall", lambda: self.uninstall(number)))
        choices.append(self.choice("Back", self.show))
        said = {"own": "It has not come from the Pi Store. So it is never updated from there.", "clone": f"This copy is of {day(mine.date)}."}
        version = f"Version {mine.version}" if mine.version else said.get(mine.kind, "")
        return self._open(mine.name, choices, (version,), back=self.show, update=update)

    def uninstall(self, number, *, from_shop=False, back=None, done=None):
        """Ask before anything goes. ``back`` and ``done``: where that leads, if not to the panel with the apps."""
        mine = self.now.mine.get(number)
        if mine is None:
            return True

        def leave():
            self.screen.panel = None
            return True

        def act(data):
            def go():
                self.screen.store.remove(number, data=data, packages=bool(farewell(self.now.goes.get(number))))     # they only go if somebody has read that here
                return leave() if from_shop else (done or self.show)()
            return go

        def update(panel):
            self.screen.store.weigh(number, going=True)
            more = farewell(self.now.goes.get(number))
            if more != update.more:
                update.more = more
                panel.lines = tuple(part for line in (*lines, more) for part in self.screen.pen.lines(line, 23, 720))

        back = back or (leave if from_shop else lambda: self.one(number))
        things, lines, update.more = kept(mine.data), [losses(self.now, number)], ""
        choices = [self.choice("Cancel", back), self.choice("Uninstall", act(False))]
        if things:
            lines.append(f"What it remembers, such as settings and saves, stays, unless you delete that as well: {places(things)}")
            choices.append(self.choice("Uninstall and delete what it remembers", act(True), lambda: self._remembered(number)))
        shown = tuple(part for line in lines for part in self.screen.pen.lines(line, 23, 720))
        return self._open(f"Uninstall {mine.name}?", choices, shown, back=back, update=update)

    def _remembered(self, number):
        """How much that is, as far as it is known. Adding it up here would hold up the picture."""
        thing = self.screen.storage.now.thing("app", number) if self.screen.storage is not None else None
        return amount(thing.data + thing.cache) if thing is not None else ""
