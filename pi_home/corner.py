"""The icons in the upper right corner, for the hotspot, Bluetooth and the network. They tell who is connected, and open the panel for that.

If there is something to say about the power or the room on the card, it is a line in front of them.
"""

import math

from .draw import W
from .nm import readable

SIZE, STEP, Y = 40, 68, 58          # of the icons, and how far they are apart
DIM = 0.24                          # of the arcs that are not received
LEVELS = -62, -72, -82              # dBm from which on there are three arcs, two and one
WORDS = "very weak", "weak", "good", "strong"
COLORS = {                          # from very weak to strong, for the light and the dark look
    "light": ((208, 40, 36), (214, 96, 0), (184, 134, 0), (0, 142, 84)),
    "dark": ((255, 100, 90), (255, 152, 60), (250, 206, 70), (80, 220, 146)),
}


def arcs(signal):
    """How many arcs of the icon are lit. ``signal`` is in percent, as NetworkManager counts it: two for each dBm above -100."""
    return sum(signal / 2 - 100 >= level for level in LEVELS)


class Corner:
    """``chosen`` is the name of the icon that has the focus while somebody is up here."""

    def __init__(self, screen):
        self.screen, self.chosen = screen, "network"

    # -- what there is ----------------------------------------------------------------------
    def marks(self):
        """(name, what to say about it, what it opens), from the left to the right."""
        screen, now, near = self.screen, self.screen.net.now, self.screen.radio.now
        found = []
        if screen.supply is not None and screen.supply.is_news:
            found.append(("bolt", "The Raspberry Pi gets too little power. See what helps", screen.supplying.from_corner))
        if screen.storage is not None and screen.storage.now.line:
            found.append(("card", f"{screen.storage.now.line}. See what takes the room", screen.storing.from_corner))
        if screen.watch is not None and screen.watch.watching:
            others = screen.watch.watching
            found.append(("eye", f"{others} other device{'s show' if others > 1 else ' shows'} this display", screen.looking.from_corner))
        if now.hotspot:
            guests = f"{now.guests} phone{'s' if now.guests != 1 else ''} connected" if now.guests else "ready, no phone connected"
            found.append(("hotspot", f"Hotspot {readable(now.ssid)}: {guests}", screen.connect.show if now.ready else screen.connect.explain))
        if screen.hearing.there:
            output = screen.sound.now.current
            level, muted = screen.sound.state
            found.append(("sound", f"Sound: {output.name if output else 'nothing'}, {'off' if muted else f'{level}%'}", screen.hearing.from_corner))
        if near.there:
            on = [device.name for device in near.devices if device.connected]
            found.append(("bluetooth", f"Bluetooth: {', '.join(on) if on else 'nothing connected'}", screen.devices.show))
        level = f" ({now.level} dBm)".replace("-", "\N{MINUS SIGN}") if now.level else ""
        said = (f"{now.busy} \N{HORIZONTAL ELLIPSIS}" if now.busy else f"Wi-Fi: {readable(now.wifi)}, {WORDS[arcs(now.signal)]}{level}" if now.wifi
                else f"Cable: {now.cable_address}" if now.cable == "on" else "Wi-Fi: not connected")
        found.append(("network", said, screen.connect.quick) if now.ready else ("network", "Network", screen.connect.explain))
        return found

    def places(self):
        """[(mark, middle)]"""
        clock, marks = self.screen.clock(), self.marks()
        x = W - 60 - (self.screen.pen.width(clock, 28) + 30 if clock else 0) - SIZE / 2
        return [(mark, x - (len(marks) - 1 - number) * STEP) for number, mark in enumerate(marks)]

    @property
    def mark(self):
        """The one with the focus."""
        return self._mark(self.marks())

    def _mark(self, marks):
        return next((mark for mark in marks if mark[0] == self.chosen), marks[-1])

    # -- what people do ------------------------------------------------------------------------
    def step(self, by):
        names = [name for name, _, _ in self.marks()]
        self.chosen = names[min(len(names) - 1, max(0, names.index(self.mark[0]) + by))]

    def open(self):
        self.mark[2]()

    def point(self, x, y):
        """Whether the mouse is at one of them. It then has the focus."""
        places = self.places()
        first = places[0][0][0]
        for (name, _, _), middle in places:
            words = self.screen.pen.width(self._line(name), 22) + 44 if name == first and self._line(name) else 0
            if -STEP / 2 - words < x - middle < STEP / 2 and abs(y - Y) < 32:
                self.chosen = name
                return True
        return False

    def _line(self, name):
        """What stands beside an icon at the left end."""
        return {"bolt": "Too little power", "card": self.screen.storage.now.line if self.screen.storage is not None else ""}.get(name, "")

    # -- how it looks ------------------------------------------------------------------------------
    def color(self, signal):
        return COLORS[self.screen.settings.theme][arcs(signal)]

    def draw(self, look, places, focus):
        """``places``: from the method of that name. It takes a moment, so once for each frame has to do."""
        pen, chosen = self.screen.pen, self._mark([mark for mark, _ in places])[0]
        line = self._line(places[0][0][0])      # only the icon at the left end has room for one
        if line:
            pen.text(line, places[0][1] - 44, Y - 1, 22, look.soft, align=1.0)
        for (name, said, _), x in places:
            if focus and name == chosen:
                pen.ring(x, Y, 60, 60, 30, self.screen.glow(look), thick=4.0, glow=8.0)
                pen.plate(x, Y, 60, 60, 30, look.panel)
                half = min(560, pen.width(said, 22, bold=True)) / 2
                pen.text(said, min(W - 60 - half, x), Y + 56, 22, look.accent, bold=True, fit=560)
            if name == "network":
                self._draw_network(look, x, look.panel if focus and name == chosen else look.ground)
            elif name == "hotspot":
                self._draw_hotspot(look, x)
            elif name == "sound":
                self._draw_sound(look, x, look.panel if focus and name == chosen else look.ground)
            elif name == "card":
                pen.draw(self.screen.icons[name], x, Y, SIZE, SIZE, color=look.accent if self.screen.storage.now.short else look.text)
            elif name == "bolt":
                pen.draw(self.screen.icons[name], x, Y, SIZE, SIZE, color=COLORS[self.screen.settings.theme][0 if self.screen.supply.low else 1])
            elif name == "eye":
                pen.draw(self.screen.icons[name], x, Y, SIZE, SIZE, color=look.accent)
            else:
                on = any(device.connected for device in self.screen.radio.now.devices)
                pen.draw(self.screen.icons[name], x, Y, SIZE, SIZE, color=look.text, alpha=1.0 if on else 0.45)

    def _draw_hotspot(self, look, x):
        """Gray while it only waits for phones. Green, and with their number, once there are some."""
        pen, guests = self.screen.pen, self.screen.net.now.guests
        color = self.color(100) if guests else look.text
        pen.draw(self.screen.icons["link"], x, Y, SIZE, SIZE, color=color, alpha=1.0 if guests else 0.45)
        if guests:
            pen.plate(x + 19, Y - 15, 22, 22, 11, color)
            pen.text(str(min(guests, 99)), x + 19, Y - 16, 15, look.ground, bold=True)

    def _draw_sound(self, look, x, ground):
        """More waves the louder it is, and a line through it while it is off."""
        pen, icons, (level, muted) = self.screen.pen, self.screen.icons, self.screen.sound.state
        for part, lit in ("speaker", not muted), ("wave1", level > 0 and not muted), ("wave2", level > 50 and not muted):
            pen.draw(icons[part], x, Y, SIZE, SIZE, color=look.text, alpha=1.0 if lit else 0.45 if muted else DIM)
        if muted:
            pen.draw(icons["cut"], x, Y, SIZE, SIZE, color=ground)
            pen.draw(icons["slash"], x, Y, SIZE, SIZE, color=look.text)

    def _draw_network(self, look, x, ground):
        """As many arcs as the Wi-Fi is strong, and in the color for that. They run while it is being joined, and there is a line through them without any."""
        pen, icons, now = self.screen.pen, self.screen.icons, self.screen.net.now
        joining = now.busy.startswith("Joining")
        if now.cable == "on" and not now.wifi and not joining:
            pen.draw(icons["cable"], x, Y, SIZE, SIZE, color=look.text)
            return
        color = self.color(now.signal) if now.wifi and not joining else look.text
        lit = int(self.screen.time * 3) % 4 if joining else arcs(now.signal) if now.wifi else -1
        for number, part in enumerate(("dot", "arc1", "arc2", "arc3")):
            pen.draw(icons[part], x, Y - 1, SIZE, SIZE, color=color if number <= lit else look.text, alpha=1.0 if number <= lit else DIM if lit >= 0 else 0.45)
        if lit < 0 and now.ready:
            pen.draw(icons["cut"], x, Y, SIZE, SIZE, color=ground)
            pen.draw(icons["slash"], x, Y, SIZE, SIZE, color=look.text, alpha=0.75 + 0.25 * math.sin(self.screen.time * 2))
