"""The panel about seeing the display from elsewhere: the codes for phones, the switch, and who is remembered."""

from . import adding

ROW = "Watch from elsewhere"       # in the settings


class Looking:
    def __init__(self, screen, panel, choice):
        self.screen, self.panel, self.choice = screen, panel, choice
        self._back = None

    @property
    def watch(self):
        return self.screen.watch

    def short(self):
        """For the row in the settings."""
        return "Off" if not self.watch.on else f"{self.watch.watching} watching" if self.watch.watching else "On"

    def from_settings(self):
        def back():
            self.screen.settings_panel(ROW)
            return True

        return self.show(back)

    def from_phone(self):
        def back():
            self.screen._phone()
            return True

        return self.show(back)

    def from_corner(self):
        def back():
            self.screen.panel = None
            return True

        return self.show(back)

    def codes(self, now):
        """Below each code is the whole address, for a computer: that has no camera."""
        if not (self.watch.on and (now.wifi_address or now.cable_address or now.hotspot)):
            return ()
        return tuple((heading, text, f"{below}:{self.watch.port}" if text.startswith("http://") else below) for heading, text, below in adding.codes(now, self.watch.ending()))

    def show(self, back=None):
        self._back = back or self._back
        watch, settings = self.watch, self.screen.settings

        def turn():
            settings.change(watch="off" if settings.watch == "on" else "on")
            return True

        def forget():
            watch.phones.forget()
            return True

        def rows():
            known = len(watch.phones)
            return [self.choice("Others may watch", turn, self.short),
                    *([self.choice("Forget remembered devices", forget, lambda: f"{known} device{'s' if known != 1 else ''}")] if known else []),
                    self.choice("Back", self._back)]

        def update(panel):
            now = self.screen.net.now
            found = self.codes(now)
            panel.lines = () if found else ("There is no network yet. Choose one in the settings, under Network.",) if watch.on else ("A phone or a computer can show what is on this display, and press buttons.", "It needs the code from here once.")
            if found != panel.codes:
                for image in panel.images:
                    if image is not None:
                        self.screen.pen.forget(image)
                panel.codes, panel.images = found, [self.screen._code(text) for _, text, _ in found]
            if len(watch.phones) != update.known:
                update.known, panel.choices = len(watch.phones), rows()
                panel.focus = min(panel.focus, len(panel.choices) - 1)

        update.known = len(watch.phones)
        self.screen.panel = self.panel("Watch on a phone or a computer", rows(), back=self._back, update=update, width=800)
        update(self.screen.panel)
        return True
