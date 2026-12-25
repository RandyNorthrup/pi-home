"""A keyboard on the display, for a controller, the remote control of a TV, or a mouse. A real keyboard simply types."""

from .draw import H, W

LETTERS = "1234567890", "qwertyuiop", "asdfghjkl'", "zxcvbnm-_."
MARKS = "!@#$%^&*()", "-_=+[]{}\\|", ";:'\",.<>/?", "`~"
KEY_W, KEY_H, GAP = 86, 58, 8               # of the keys
WIDE, HIGH = 1000, 590                      # of the panel
FIELD_Y, FIRST_Y = 196, 266                 # middle of the text, and of the first row
LAST = 1.0                                  # seconds that the newest letter of a password can be read


class Keyboard:
    """``done`` gets the text. It returns what is wrong with it, or nothing. ``leave`` is called without one."""

    def __init__(self, title, done, leave, *, secret=False, button="Join", most=63):
        self.title, self.done, self.leave, self.button, self.most = title, done, leave, button, most
        self.text, self.wrong, self.secret, self.private = "", "", secret, secret
        self.capitals = self.marks = False
        self.row, self.at, self._age = 1, 0, LAST

    def rows(self):
        """The keys, row by row: (label, what it does, middle, width)."""
        rows, left = [], W / 2 - (10 * KEY_W + 9 * GAP) / 2
        for letters in MARKS if self.marks else LETTERS:
            letters = letters.upper() if self.capitals and not self.marks else letters
            rows.append([(letter, letter, left + number * (KEY_W + GAP) + KEY_W / 2, KEY_W) for number, letter in enumerate(letters)])
        last, x = [], left
        for label, act, wide in (("Capitals", "shift", 1.6), ("abc" if self.marks else "#+=", "marks", 1), ("Space", " ", 2.6), ("Delete", "erase", 1.4),
                                 *((("Show" if self.secret else "Hide", "show", 1.2),) if self.private else ()), (self.button, "done", 2.2 if self.private else 3.4)):
            width = wide * (KEY_W + GAP) - GAP
            last.append((label, act, x + width / 2, width))
            x += width + GAP
        return [*rows, last]

    # -- what people do -----------------------------------------------------------------------
    def obey(self, word):
        rows = self.rows()
        if word == "ok":
            self._press(rows[self.row][self.at][1])
        elif word in ("erase", "shift", "done"):
            self._press(word)
        elif word == "back":
            self.leave()
        elif word in ("left", "right"):
            self.at = (self.at + (1 if word == "right" else -1)) % len(rows[self.row])
        elif word in ("up", "down"):
            x = rows[self.row][self.at][2]
            self.row = (self.row + (1 if word == "down" else -1)) % len(rows)
            self.at = min(range(len(rows[self.row])), key=lambda number: abs(rows[self.row][number][2] - x))

    def type(self, letters):
        """From a real keyboard. Its Enter key then means that the text is complete."""
        for letter in letters:
            self._add(letter)
        self.row = len(self.rows()) - 1
        self.at = len(self.rows()[self.row]) - 1

    def _add(self, letter):
        if len(self.text) < self.most:
            self.text, self.wrong, self._age = self.text + letter, "", 0.0

    def _press(self, act):
        if act == "erase":
            self.text, self.wrong, self._age = self.text[:-1], "", LAST
        elif act == "shift":
            self.capitals, self.marks = not self.capitals or self.marks, False
        elif act == "marks":
            self.marks = not self.marks
        elif act == "show":
            self.secret = not self.secret
        elif act == "done":
            self.wrong = self.done(self.text) or ""
        else:
            self._add(act)

    def point(self, x, y, click):
        for row, keys in enumerate(self.rows()):
            if abs(y - self._y(row)) < KEY_H / 2:
                for at, (_, act, middle, width) in enumerate(keys):
                    if abs(x - middle) < width / 2:
                        self.row, self.at = row, at
                        if click:
                            self._press(act)
                        return

    # -- how it looks ---------------------------------------------------------------------------
    @staticmethod
    def _y(row):
        return FIRST_Y + row * (KEY_H + GAP) + (10 if row == 4 else 0)

    def draw(self, pen, look, glow, dt):
        self._age += dt
        middle = 354
        pen.rect(0, 0, W, H, (0, 0, 0), 0.45)
        pen.plate(W / 2, middle - 24, WIDE, HIGH - 20, 26, look.panel)
        pen.text(self.title, W / 2, 84, 28, look.text, bold=True, fit=WIDE - 80)
        pen.text(self.wrong, W / 2, 128, 22, look.accent, fit=WIDE - 80)
        shown = self.text
        if self.secret and shown:
            shown = "\N{BULLET}" * (len(shown) - 1) + (shown[-1] if self._age < LAST else "\N{BULLET}")
        pen.plate(W / 2, FIELD_Y - 16, 10 * KEY_W + 9 * GAP, 56, 12, look.ground)
        wide = pen.width(shown, 30)
        fit = min(1.0, (WIDE - 130) / wide) if wide else 1.0
        pen.text(shown, W / 2, FIELD_Y - 18, 30, look.text, fit=WIDE - 130)
        pen.rect(W / 2 + wide * fit / 2 + 3, FIELD_Y - 34, 3, 34, look.accent, 0.9)
        rows = self.rows()
        for row, keys in enumerate(rows):
            for at, (label, act, x, width) in enumerate(keys):
                y = self._y(row)
                if (row, at) == (self.row, self.at):
                    pen.ring(x, y, width, KEY_H, 12, glow, thick=4.0, glow=7.0)
                on = act == "shift" and self.capitals and not self.marks
                pen.plate(x, y, width, KEY_H, 12, look.accent if on or act == "done" else look.key)
                pen.text(label, x, y - 1, 28 if len(label) == 1 else 22, look.panel if on or act == "done" else look.text, bold=act == "done")
