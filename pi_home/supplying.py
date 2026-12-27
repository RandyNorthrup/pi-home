"""The panels about the power supply: that it is too weak, what helps, and a test."""

from .supply import SLOW, WEAK, draws, minutes

TITLE = "Power supply"
ROW, TIP, NOTE = 46, 44, 32     # how high a line about a device is, one about what helps, and the small one below that


class Supplying:
    def __init__(self, screen, panel, choice):
        self.screen, self.panel, self.choice = screen, panel, choice

    @property
    def supply(self):
        return self.screen.supply

    @property
    def there(self):
        return self.supply is not None and self.supply.there

    def short(self):
        """For the row in the settings."""
        return "Too weak" if self.supply.low or self.supply.is_news else "Good"

    def from_settings(self):
        def back():
            self.screen.settings_panel(TITLE)
            return True

        return self.show(back)

    def from_corner(self):
        def back():
            self.screen.panel = None
            return True

        return self.show(back)

    def tell(self, name, short, seconds):
        """An app has suffered. People would think that it is the app."""
        text = f"{name} was slower than it can be. For {minutes(short)} of {minutes(seconds)} the Raspberry Pi did not get enough power."
        self.screen.panel = self.panel("Not enough power", [self.choice("See what helps", self.from_corner), self.choice("Close", lambda: False)],
                                       tuple(self.screen.pen.lines(text, 23, 740)), width=800)

    def show(self, back):
        supply = self.supply
        found = []

        def update(panel):
            weak = supply.low or supply.short() > 0
            panel.lines = (supply.found if supply.found and supply.testing is None else supply.state() if supply.testing is None
                           else f"Everything is busy now, for {round(supply.left)} seconds \N{HORIZONTAL ELLIPSIS}",)
            found[:] = seen(self.screen.time) if weak else []
            panel.high = 74 + ROW * len(found) + TIP * len(supply.tips(found)) + NOTE + 2 if weak else 0
            panel.paint = paint if weak else None

        def seen(now, kept=[None, []]):  # noqa: B006  something may be plugged in while people read this
            if kept[0] is None or not 0 <= now - kept[0] < 2:
                kept[:] = now, draws()[:3]
            return kept[1]

        def paint(look, left, top, width):
            pen, right = self.screen.pen, left + width
            pen.text(SLOW, left + width / 2, top + 14, 21, look.soft, fit=width)
            y = top + 62
            for draw in found:
                pen.plate(left + width / 2, y, width, ROW - 6, 10, look.ground)
                pen.text(draw.name, left + 18, y - 1, 22, look.text, align=0.0, fit=width - 220)
                pen.text(f"up to {draw.most} mA", right - 18, y - 1, 22, look.text, bold=True, align=1.0)
                y += ROW
            y += 6
            for number, tip in enumerate(supply.tips(found), 1):
                pen.plate(left + 16, y, 30, 30, 15, look.accent)
                pen.text(str(number), left + 16, y - 1, 19, look.panel, bold=True)
                pen.text(tip, left + 44, y - 1, 23, look.text, bold=True, align=0.0, fit=width - 48)
                if number == 1:         # it belongs to the advice about the power supply
                    pen.text(WEAK, left + 44, y + 29, 20, look.soft, align=0.0, fit=width - 48)
                    y += NOTE
                y += TIP

        def test():
            supply.test()
            return True

        self.screen.panel = self.panel(TITLE, [self.choice("Test the power", test, lambda: "Takes 15 seconds" if supply.testing is None else "Is on"), self.choice("Back", back)],
                                       back=back, update=update, width=880)
        update(self.screen.panel)
        return True
