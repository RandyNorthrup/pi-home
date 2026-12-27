"""The panels about files: how a phone or a computer brings them here, and the switch for the network share."""

from . import network, share


def codes(now, ending):
    """The codes of the panel for phones, but they lead to the page for files, and into it."""
    found, _ = network.codes(now)
    return tuple((heading, f"http://{_host(text)}{ending}" if text.startswith("http://") else text, _host(f"http://{below}") if text.startswith("http://") else below) for heading, text, below in found)


def _host(address):
    return address.removeprefix("http://").split(":")[0]


def brief(name, most=44):
    """A long name without its middle. Its end says what kind of file it is."""
    return name if len(name) <= most else f"{name[:most - 13].rstrip()} ... {name[-8:].lstrip()}"


def by_hand(now):
    """For a computer, which has no camera for the code."""
    port = "" if network.REDIRECT.exists() else f":{network.PORT}"
    near = [now.wifi_address or now.cable_address.split(":")[0] or (now.portal.split(":")[0] if now.hotspot else ""), now.bluetooth]
    first, blue = (f"{address}{port}" if address else "" for address in near)
    if not first and not blue:
        return "There is no network yet. Choose one in the settings, under Network."
    if not first or not blue:
        return f"Or open {first or blue} in a browser and choose Files."
    return f"In a browser: {first}, over Bluetooth: {blue}"


class Adding:
    def __init__(self, screen, panel, choice):
        self.screen, self.panel, self.choice = screen, panel, choice
        self._back = None

    @property
    def desk(self):
        return self.screen.desk

    def short(self):
        """For the row in the settings."""
        return "Arriving" if self.desk.files.coming() else "Add with a phone or a PC" if self.desk.files.room() else "The card is full"

    def _dots(self):
        return "." * (1 + int(self.screen.time * 2) % 3)

    def _open(self, *words, **more):
        self.screen.panel = self.panel(*words, **more)
        self.screen.panel.update(self.screen.panel)
        return True

    # -- the codes ---------------------------------------------------------------------------
    def from_settings(self):
        def back():
            self.screen.settings_panel("Files")
            return True

        return self.show(back)

    def from_phone(self):
        def back():
            self.screen._phone()
            return True

        return self.show(back)

    def show(self, back=None):
        self._back = back or self._back

        def update(panel):
            coming, now = self.desk.files.coming(), self.screen.net.now
            line = f"{brief(coming[0])} is arriving: {int(coming[1] * 100)}%" if coming else by_hand(now)
            panel.lines = (line,) if line else ()
            found = codes(now, self.desk.ending())
            if found != panel.codes:
                for image in panel.images:
                    if image is not None:
                        self.screen.pen.forget(image)
                panel.codes, panel.images = found, [self.screen._code(text) for _, text, _ in found]

        rows = [self.choice("Share files in the network", self.share, self._how)] if self.desk.share is not None else []
        return self._open("Add films, music, pictures and games", [*rows, self.choice("Back", self._back)], back=self._back, update=update, focus=len(rows))

    # -- the network share ------------------------------------------------------------------------
    def _how(self):
        now = self.desk.share.now
        return "One moment" if now.busy else "On" if now.on else "Off"

    def share(self, focus=0):
        """The switch, and once it is on, what to type on which computer."""
        desk = self.desk

        def turn():
            desk.share.switch(not desk.share.now.on)
            return True

        def rows():
            now, found = desk.share.now, [self.choice("Share files in the network", turn if desk.share.now.there else None, self._how)]
            if now.on:
                name = share.name()
                found += [self.choice(label, None, lambda what=what: what) for label, what in (
                    ("Type this on Windows", share.windows(name)), ("On a Mac or a phone", share.others(f"{name}.local")), ("Name", share.USER), ("Password", now.password))]
                found.append(self.choice("Help and a new password", self.help))
            return [*found, self.choice("Back", self.show)]

        def update(panel):
            now = desk.share.now
            seen = now.there, now.on, now.password
            if seen != update.seen:
                update.seen, panel.choices, panel.focus = seen, rows(), 0
            if now.busy:
                panel.lines = (now.busy + self._dots(),)
            elif now.note or not now.there:
                panel.lines = tuple(self.screen.pen.lines(now.note or "This needs the installer once more: sudo pi-home/scripts/install.sh", 23, 780))
            else:
                panel.lines = () if now.on else ("Every computer in the same network can then copy files here,", "with a name and a password that you see here.")

        update.seen = desk.share.now.there, desk.share.now.on, desk.share.now.password
        return self._open("Share files in the network", rows(), back=self.show, update=update, width=860, focus=focus)

    def help(self):
        now, host = self.desk.share.now, share.name()
        near = next(iter(share.addresses(self.screen.net.now)), "")
        lines = [
            "Windows: open File Explorer and type it into the line at the top.",
            "Mac: in the Finder, press Command and K. iPhone and iPad: in the app Files,",
            "touch the three dots, then Connect to Server. Android: in an app for files.",
            *([f"If {host} is not found, type {near} instead of {host} or {host}.local."] if near else []),
        ]

        def renew():
            self.desk.share.switch(True, renew=True)
            return self.share()

        return self._open("How to use it", [*([self.choice("Make a new password", renew)] if now.on else []), self.choice("Back", self.share)], tuple(lines), back=self.share, update=lambda panel: None, width=940, focus=1)
