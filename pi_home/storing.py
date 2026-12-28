"""The panels about the card: what takes the room on it, cleaning it up, and deleting files."""

from .clean import WORDS
from .files import words as amount
from .storage import WORTH, many
from .store import INSTALLER

ROW = "Storage"             # in the settings
WIDE = 900
PARTS = "Apps", "Games and files", "System", "Can be cleaned", "Free"
COLORS = {                  # of all but the last one, for the light and the dark look. People who see few colors can tell them apart as well
    "light": ((37, 125, 224), (0, 165, 130), (106, 76, 226), (232, 100, 31)),
    "dark": ((74, 154, 240), (0, 174, 142), (152, 134, 239), (238, 117, 50)),
}
OF = {"app": 0, "home": 0, "folder": 1, "rest": 1, "system": 2}      # which part something belongs to
ABOVE, BAR, LEGEND, SQUARE = 6, 26, 74, 14      # how high the room above the bar, the bar and the words below it are, and the side of a small square
GAP = 2                                 # between two parts of the bar


def brief(name, most=46):
    """A long name without its middle. Its end is of use as well: it tells what kind of file it is."""
    return name if len(name) <= most else f"{name[:most - 15].rstrip()}\N{HORIZONTAL ELLIPSIS}{name[-14:].lstrip()}"


def listed(names, most=3):
    """"Arcade, Cinema and 2 others"."""
    names = list(names) if len(names) <= most else [*names[:most - 1], f"{len(names) - most + 1} others"]
    return " and ".join(part for part in (", ".join(names[:-1]), *names[-1:]) if part)


def about(waste):
    """What can be cleaned up, for people."""
    if waste.kind == "caches" and waste.of:
        return f"Caches of {listed(waste.of)}"
    return f"Programs no app needs: {listed(waste.of, 2)}" if waste.kind == "packages" and waste.of else WORDS[waste.kind]


def missing(now):
    """What somebody has to do before all of it can be cleaned up, or nothing."""
    return f"Packages and logs can go as well after this, once: {INSTALLER}" if any(waste.root for waste in now.waste) and not now.helper else ""


class Storing:
    def __init__(self, screen, panel, choice):
        self.screen, self.panel, self.choice = screen, panel, choice
        self._back, self.marked, self.trail = None, set(), []       # marked: of the files in a folder. trail: (path, title, item) of the folders that somebody has gone into

    @property
    def storage(self):
        return self.screen.storage

    @property
    def now(self):
        return self.storage.now

    def short(self):
        """For the row in the settings."""
        return f"{amount(self.now.free)} free" if self.now.total else ""

    def _dots(self, words):
        return words + "." * (1 + int(self.screen.time * 2) % 3)

    def _lines(self, *others):
        """What happens right now, or how the last thing went, and then these."""
        now = self.now
        said = self._dots(now.busy) if now.busy else now.note
        return (*self.screen.pen.lines(said, 23, WIDE - 80, most=2), *(line for line in others if line))

    @staticmethod
    def _first(choices, wanted):
        """The number of this choice if it does something, or of the first one that does."""
        able = [at for at, choice in enumerate(choices) if choice.act]
        return next((at for at in able if wanted(choices[at])), able[0])

    def _open(self, title, choices, update, **more):
        self.screen.panel = self.panel(title, choices, update=update, width=WIDE, tells=True, **more)
        update(self.screen.panel)
        return True

    # -- the whole card ------------------------------------------------------------------------
    def from_settings(self):
        def back():
            self.screen.settings_panel(ROW)
            return True

        self.storage.forget_note()
        return self.show(back)

    def from_corner(self):
        def back():
            self.screen.panel = None
            return True

        self.storage.forget_note()
        self.storage.seen()
        return self.show(back)

    def show(self, back=None, focus=""):
        """``focus``: the key of the row that has it."""
        self._back, self.trail, self.marked = back or self._back, [], set()

        def rows():
            now = self.now
            found = [(thing.size + thing.cache, self._row(thing)) for thing in now.things]
            if now.total and now.known:
                found.append((now.parts[2], self.choice("The system", self._system, lambda: amount(self.now.parts[2]), key="system", color=self._color("system"))))
            found.sort(key=lambda row: -row[0])
            return [*(row for _, row in found), *self._buttons()]

        def seen():
            now = self.now
            return tuple(thing.key for thing in now.things), now.known, now.busy, sum(waste.size for waste in now.waste) >= WORTH, now.parts[2] // WORTH

        def update(panel):
            now = self.now
            self.storage.look()
            panel.title = f"Storage: {amount(now.free)} of {amount(now.total)} free" if now.total else "Storage"
            disk = f"Your files are on another disk: {amount(now.other[1])} of {amount(now.other[0])} are free there" if now.other else ""
            panel.lines = self._lines(disk, "" if now.known else self._dots("Counting everything for the first time"))
            panel.rows = 6 - max(0, len(panel.lines) - 1)
            if seen() != update.seen:
                key = focus if update.seen is None else panel.choices[panel.focus].key
                update.seen, panel.choices = seen(), rows()
                panel.focus = self._first(panel.choices, lambda choice: choice.key == key)

        update.seen = None
        return self._open("Storage", rows(), update, kept=2, high=ABOVE + BAR + LEGEND, paint=self._paint, back=self._back)

    def _color(self, kind):
        return lambda: COLORS[self.screen.settings.theme][OF[kind]]

    def _row(self, thing):
        def how():
            now = self.now.thing(thing.kind, thing.id) or thing
            return f"{amount(now.size + now.cache)}, {many(now.files)}" if thing.kind in ("folder", "rest") and now.files else "Empty" if thing.kind == "folder" else amount(now.size + now.cache)

        def act():
            self.storage.forget_note()
            if thing.kind == "app":
                return self.app(thing.id)
            return self._about("Pi Home", "This is the home screen itself, so it stays.") if thing.kind == "home" else self.folder([(thing.id, thing.name, None)])
        return self.choice(brief(thing.name, 36), act, how, key=thing.key, color=self._color(thing.kind))

    def _buttons(self):
        now, most = self.now, sum(waste.size for waste in self.now.waste)
        if now.busy or most < WORTH:
            first = self.choice("Clean up", None, lambda: "One moment" if self.now.busy else "Everything is tidy" if self.now.known else "Still counting", key="clean")
        else:
            first = self.choice("Clean up", self.clean, lambda: f"{amount(self.now.spare or most)} can go", key="clean")
        return [first, self.choice("Back", self._back, key="back")]

    def _system(self):
        return self._about("The system", "This is Raspberry Pi OS with its programs, and what else is on the card.", "Pi Home leaves it alone, apart from what can be cleaned up.")

    def _about(self, title, *lines):
        self.screen.panel = self.panel(title, [self.choice("Back", self.show)], lines, width=WIDE, back=self.show)
        return True

    def _paint(self, look, left, top, wide):
        """The card as a bar, and below it what each part is. A part that is very small can be seen all the same."""
        pen, now, colors, top = self.screen.pen, self.now, COLORS[self.screen.settings.theme], top + ABOVE
        pen.plate(left + wide / 2, top + BAR / 2, wide, BAR, 6, look.key)
        if not now.total:
            return
        parts = now.parts
        sizes = [max(4.0, wide * part / now.total) if part >= WORTH else 0.0 for part in parts[:-1]]
        less, x = min(1.0, wide / max(1.0, sum(sizes))), left
        for size, color in zip(sizes, colors, strict=True):
            if size:
                pen.rect(x, top, max(2.0, size * less - GAP), BAR, color)
                x += size * less
        figure = pen.width("888.8 GB", 22, bold=True)
        rooms = [SQUARE + 8 + max(figure, pen.width(name, 19)) for name in PARTS]
        between = (wide - sum(rooms)) / (len(rooms) - 1)
        for number, (name, part) in enumerate(zip(PARTS, parts, strict=True)):
            x = left + sum(rooms[:number]) + number * between
            pen.rect(x, top + BAR + 17, SQUARE, SQUARE, colors[number] if number < len(colors) else look.key)
            pen.text(name, x + SQUARE + 8, top + BAR + 23, 19, look.soft, align=0.0)
            pen.text((amount(part) if part else "Nothing") if now.known or number == len(PARTS) - 1 else "\N{HORIZONTAL ELLIPSIS}", x + SQUARE + 8, top + BAR + 49, 22, look.text, align=0.0, bold=True)

    # -- cleaning up -------------------------------------------------------------------------------
    def clean(self):
        def rows():
            now = self.now
            found = [self.choice(about(waste), None, lambda waste=waste: amount(waste.size) + ("" if waste in self.now.can_go or not waste.root or self.now.helper else ", not yet"), key=waste.kind) for waste in now.waste]
            return [*found, self.choice("Clean up now", go, lambda: f"Frees {amount(self.now.spare)}") if now.can_go else self.choice("Clean up now", None, lambda: "Nothing can go yet"), self.choice("Back", back)]

        def go():
            self.storage.clean()
            return self.show()

        def back():
            return self.show(focus="clean")

        def update(panel):
            if self.now.waste != update.waste:
                update.waste, panel.choices = self.now.waste, rows()
                panel.focus = next((at for at in (panel.focus, len(panel.choices) - 2) if at < len(panel.choices) and panel.choices[at].act), len(panel.choices) - 1)

        update.waste = self.now.waste
        lines = ("Nobody misses any of this. Your files, saves and settings stay.", *([missing(self.now)] if missing(self.now) else []))
        return self._open("Clean up", rows(), update, lines=lines, kept=2, rows=len(WORDS) + 2, back=back)

    # -- an app ----------------------------------------------------------------------------------------
    def app(self, number):
        def find():
            return self.now.thing("app", number)

        def facts(part):
            return lambda: amount(getattr(find(), part)) if find() and getattr(find(), part) else "Nothing"

        def clear():
            self.storage.clear(number)
            return True

        def hoard(one):
            """What comes back after hours only. Its row leads to the question."""
            act = None if self.now.busy or not one.size else lambda: self._ask_hoard(number, one)
            return self.choice(one.title, act, lambda: amount(one.size) if one.size else "Nothing", key=one.path)

        def back():
            return self.show(focus=f"app:{number}")

        def uninstall():
            return self.screen.care.uninstall(number, back=lambda: self.app(number), done=self.show)

        def rows():
            thing = find()
            return [
                self.choice("The app itself", None, facts("code")), self.choice("What it remembers, such as settings and saves", None, facts("data")),
                self.choice("Its cache, which comes back by itself", None, facts("cache")),
                *map(hoard, thing.costly),
                *([self.choice("Clear the cache", clear, lambda: f"Frees {amount(find().cache) if find() else ''}")] if thing.cache and not self.now.busy else []),
                *([self.choice("Uninstall", uninstall)] if self.screen.store is not None and number in self.screen.store.now.mine else []), self.choice("Back", back),
            ]

        def update(panel):
            self.storage.look()
            if find() is None:      # somebody has uninstalled it with a phone
                back()
                return
            panel.lines = self._lines()
            state = bool(find().cache), self.now.busy, find().costly
            if state != update.state:
                label = panel.choices[panel.focus].label if update.state else "Clear the cache"
                update.state, panel.choices = state, rows()
                if label not in [choice.label for choice in panel.choices]:
                    label = "Back"          # never the button that takes the app away
                panel.focus = self._first(panel.choices, lambda choice: choice.label == label)

        thing = find()
        if thing is None:
            return self.show()
        update.state = None
        return self._open(thing.name, rows(), update, back=back, rows=6)

    def _ask_hoard(self, number, one):
        """``one``: a storage.Hoard. People read first what is different without it."""
        def back():
            return self.app(number)

        def go():
            self.storage.drop(number, one.path)
            return self.app(number)

        lines = [line for text in (one.loss, "Your files, saves and settings stay.") for line in self.screen.pen.lines(text, 23, WIDE - 80)]
        self.screen.panel = self.panel(f"Delete \N{LEFT DOUBLE QUOTATION MARK}{one.title}\N{RIGHT DOUBLE QUOTATION MARK}?", [self.choice("Cancel", back), self.choice("Delete", go, lambda: f"Frees {amount(one.size)}")], lines, width=WIDE, back=back)
        return True

    # -- a folder ------------------------------------------------------------------------------------------
    def folder(self, trail, focus=""):
        """``trail``: (path, title, item) of the folder and those around it. ``item`` is None for one that belongs to an app."""
        path, title, whole = trail[-1]
        self.trail, self.marked = trail, set()
        self.storage.open(path)

        def listing():
            return self.now.listings.get(path)

        def mark(item):
            def act():
                self.marked ^= {item.mark}
                return True
            return act

        def into(item):
            def act():
                self.storage.forget_note()
                return self.folder([*trail, (f"{path}/{item.name}".strip("/"), item.name, item)])
            return act

        def back():
            if len(trail) > 1:
                return self.folder(trail[:-1], focus=whole.mark)
            return self.show(focus=f"{'folder' if path else 'rest'}:{path}")

        def row(item):
            if item.folder:
                return self.choice(brief(item.label), into(item), lambda: f"{amount(item.size)}, {many(item.files)}", icon="folder", key=item.mark)
            return self.choice(brief(item.label), mark(item), lambda: amount(item.size), mark=lambda: item.mark in self.marked, key=item.mark)

        def rows():
            found, items = listing(), listing().items if listing() else ()
            words = "" if items else "One moment" if found is None or found.looking else "This folder is not there any more" if found.gone else "Nothing is in here"
            more = found.count - len(items) if found else 0
            return [
                *map(row, items), *([self.choice(words, None)] if words else []), *([self.choice(f"and {many(more, 'smaller one')}", None)] if more else []),
                *buttons(items),
            ]

        def buttons(items):
            chosen, found = [item for item in items if item.mark in self.marked], [self.choice("Back", back, key="back")]
            if self.now.busy:
                return [self.choice("One moment", None), *found]
            if chosen:
                return [self.choice(f"Delete {many(len(chosen))}", lambda: self._ask(trail, chosen), lambda: amount(sum(item.size for item in chosen)), key="delete"), *found]
            if whole is not None:
                return [self.choice("Delete this whole folder", lambda: self._ask(trail[:-1], [whole]), lambda: amount(whole.size), key="whole"), *found]
            return [self.choice("Mark the files that you want to delete" if any(not item.folder for item in items) else "Choose a folder to see what is in it", None), *found] if items else found

        def update(panel):
            if listing() is None:       # others have looked at so many folders that this one was forgotten
                self.storage.open(path)
            found = listing()
            help_ = " Right leads to the buttons, left back." if panel.long else ""
            panel.lines = self._lines() or ((f"{amount(found.size)}, the largest first.{help_}",) if found and found.items else ())
            state = listing(), frozenset(self.marked), self.now.busy
            if state != update.state:
                before = update.state and update.state[0]
                key = panel.choices[panel.focus].key if before and before.items else focus      # while it was empty, only "Back" could have the focus
                if update.state is None or state[0] is not update.state[0]:
                    self.marked &= {item.mark for item in state[0].items} if state[0] else set()
                update.state = listing(), frozenset(self.marked), self.now.busy
                panel.choices = rows()
                panel.kept = len(buttons(found.items if found else ()))
                panel.focus = self._first(panel.choices, lambda choice: choice.key == key)

        update.state = None
        return self._open(brief(title, 40), rows(), update, back=back, kept=1, rows=6)

    def _ask(self, trail, items):
        """Before something is gone for good. ``trail``: of the folder that it is in."""
        path, size = trail[-1][0], sum(item.size for item in items)

        def back():
            marked = set(self.marked)
            self.folder(trail if items[0].mark in marked else [*trail, (f"{path}/{items[0].name}".strip("/"), items[0].name, items[0])])
            self.marked = marked
            return True

        def go():
            self.storage.erase(path, [item.mark for item in items])
            return self.folder(trail)

        names = [f"\N{LEFT DOUBLE QUOTATION MARK}{brief(item.label, 58)}\N{RIGHT DOUBLE QUOTATION MARK}" + (f" with {many(item.files)}" if item.folder else "") for item in items]
        names = names if len(names) < 5 else [*names[:3], f"and {len(names) - 3} others"]
        title = "Delete this folder?" if items[0].folder else "Delete this file?" if len(items) == 1 else f"Delete {many(len(items))}?"
        self.screen.panel = self.panel(title, [self.choice("Cancel", back), self.choice("Delete", go, lambda: f"Frees {amount(size)}")], (*names, "This cannot be undone."), width=WIDE, back=back)
        return True
