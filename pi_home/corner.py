"""The icons in the upper right corner. They tell what the Raspberry Pi is connected to, and each of them opens the panel for that."""

import math

from .draw import W
from .nm import readable

SIZE, STEP, Y = 40, 68, 58          # of the icons, and how far they are apart
DIM = 0.24                          # of the arcs that are not received
STRONG, FAIR, WEAK = 66, 40, 20     # percent from which on there are three, two and one


def arcs(signal):
    """How many arcs of the icon are lit."""
    return sum(signal >= limit for limit in (STRONG, FAIR, WEAK))


def strength(signal):
    return "strong" if signal >= STRONG else "good" if signal >= FAIR else "weak"


class Corner:
    """``chosen`` is the name of the icon that has the focus while somebody is up here."""

    def __init__(self, screen):
        self.screen, self.chosen = screen, "wifi"

    # -- what there is ----------------------------------------------------------------------
    def marks(self):
        """(name, what to say about it, what it opens), from the left to the right."""
        screen, now, near = self.screen, self.screen.net.now, self.screen.radio.now
        network, found = screen.connect.show if now.ready else screen.connect.explain, []
        if now.hotspot:
            guests = f", {now.guests} phone{'s' if now.guests != 1 else ''} in it" if now.guests else ""
            found.append(("hotspot", f"Hotspot: {readable(now.ssid)}{guests}", network))
        if now.ready and now.cable in ("on", "direct"):
            found.append(("cable", f"Cable: {now.cable_address}", network))
        if near.there:
            on = [device.name for device in near.devices if device.connected]
            found.append(("bluetooth", f"Bluetooth: {', '.join(on) if on else 'nothing connected'}", screen.devices.show))
        said = f"{now.busy} \N{HORIZONTAL ELLIPSIS}" if now.busy else f"Wi-Fi: {readable(now.wifi)}, {strength(now.signal)}" if now.wifi else "Wi-Fi: not connected"
        if now.ready or not now.hotspot:
            found.append(("wifi", said if now.ready else "Network", screen.connect.quick if now.ready else network))
        return found

    def places(self):
        """[(mark, middle)]"""
        clock = self.screen.clock()
        x = W - 60 - (self.screen.pen.width(clock, 28) + 30 if clock else 0) - SIZE / 2
        marks = self.marks()
        return [(mark, x - (len(marks) - 1 - number) * STEP) for number, mark in enumerate(marks)]

    @property
    def mark(self):
        """The one with the focus."""
        marks = self.marks()
        return next((mark for mark in marks if mark[0] == self.chosen), marks[-1])

    # -- what people do ------------------------------------------------------------------------
    def step(self, by):
        names = [name for name, _, _ in self.marks()]
        self.chosen = names[min(len(names) - 1, max(0, names.index(self.mark[0]) + by))]

    def open(self):
        self.mark[2]()

    def point(self, x, y):
        """Whether the mouse is at one of them. It then has the focus."""
        for (name, _, _), middle in self.places():
            if abs(x - middle) < STEP / 2 and abs(y - Y) < 32:
                self.chosen = name
                return True
        return False

    # -- how it looks ------------------------------------------------------------------------------
    def draw(self, look, focus):
        pen, chosen = self.screen.pen, self.mark[0]
        for (name, said, _), x in self.places():
            if focus and name == chosen:
                pen.ring(x, Y, 60, 60, 30, self.screen.glow(look), thick=4.0, glow=8.0)
                pen.plate(x, Y, 60, 60, 30, look.panel)
                half = min(560, pen.width(said, 22, bold=True)) / 2
                pen.text(said, min(W - 60 - half, x), Y + 56, 22, look.accent, bold=True, fit=560)
            if name == "wifi":
                self._draw_wifi(look, x, look.panel if focus and name == chosen else look.ground)
            else:
                on = name != "bluetooth" or any(device.connected for device in self.screen.radio.now.devices)
                pen.draw(self.screen.icons[name], x, Y, SIZE, SIZE, color=look.text, alpha=1.0 if on else 0.45)

    def _draw_wifi(self, look, x, ground):
        """As many arcs as the Wi-Fi is strong. They run while it is being joined, and there is a line through them without any."""
        pen, icons, now = self.screen.pen, self.screen.icons, self.screen.net.now
        joining = now.busy.startswith("Joining")
        lit = int(self.screen.time * 3) % 4 if joining else arcs(now.signal) if now.wifi else -1
        for number, part in enumerate(("dot", "arc1", "arc2", "arc3")):
            pen.draw(icons[part], x, Y - 1, SIZE, SIZE, color=look.text, alpha=1.0 if number <= lit else DIM if lit >= 0 else 0.45)
        if lit < 0 and now.ready:
            pen.draw(icons["cut"], x, Y, SIZE, SIZE, color=ground)
            pen.draw(icons["slash"], x, Y, SIZE, SIZE, color=look.text, alpha=0.75 + 0.25 * math.sin(self.screen.time * 2))
