"""The panels about the network: how things are, the hotspot, and joining a Wi-Fi."""

from .keys import Keyboard
from .nm import readable
from .settings import OPTIONS

HOW = {
    "automatic": ("Automatically", "The hotspot comes on when there is no other network, and without a display also for the first 15 minutes."),
    "always": ("Always", "Phones can always join the hotspot."),
    "never": ("Never", "Phones have to be in the same network as this Raspberry Pi."),
}


def wrong_password(text):
    """What is wrong with a password, before anybody tries it."""
    if len(text) < 8:
        return "The password of a Wi-Fi has at least 8 characters."
    return "" if all(" " <= letter <= "~" for letter in text) else "The password of a Wi-Fi has no letters like this one."


def cable(now):
    return {"": "", "off": "Not plugged in", "waiting": "Waiting for an address", "direct": f"{now.cable_address}, without a router", "on": now.cable_address}[now.cable]


def wifi(now):
    if now.wifi:
        return ", ".join(part for part in (readable(now.wifi), now.wifi_address) if part)
    return "Not connected" if now.radios else "None in this Raspberry Pi"


def hotspot(now):
    return "Off" if not now.hotspot else f"On, {now.guests} phone{'s' if now.guests != 1 else ''} in it" if now.guests else f"On, called {readable(now.ssid)}"


def bluetooth(now):
    return f"{now.bluetooth}, for paired devices"


class Connect:
    def __init__(self, screen, panel, choice):
        self.screen, self.panel, self.choice = screen, panel, choice
        self.brief = False      # whether somebody has come from the icon, and wants to go back to the apps

    @property
    def now(self):
        return self.screen.net.now

    def short(self):
        """For the row in the settings."""
        now = self.now
        if not now.ready:
            return next(iter(now.lan), "Not connected")
        return readable(now.wifi) or ("Cable" if now.cable == "on" else "Hotspot" if now.hotspot else "Not connected")

    def _open(self, *words, **more):
        self.screen.keys, self.screen.panel = None, self.panel(*words, **more)
        self.screen.panel.update(self.screen.panel)
        return True

    # -- from the icons in the corner ---------------------------------------------------------
    def quick(self):
        """The list of Wi-Fis, without anything before it."""
        self.brief = True
        return self.places()

    def explain(self):
        self.screen.say("Network", "Pi Home does not look after the network here. Its installer sets that up.")

    def _back(self):
        """From the list: to where somebody has come from."""
        if not self.brief:
            return self.show()
        self.screen.keys = self.screen.panel = None
        return True

    # -- the first panel ---------------------------------------------------------------------
    def show(self):
        self.brief = False
        now, settings = self.now, self.screen.settings
        if not now.ready:
            return True

        def turn():
            options = OPTIONS["hotspot"]
            self.screen.net.choose(options[(options.index(settings.hotspot) + 1) % len(options)])
            return True

        def update(panel):
            now = self.now
            panel.lines = (now.busy + "." * (1 + int(self.screen.time * 2) % 3) if now.busy else now.note or now.limit or HOW[settings.hotspot][1],)

        rows = [self.choice(name, None, lambda what=what: what(self.now)) for name, what in (("Cable", cable), ("Wi-Fi", wifi), ("Hotspot", hotspot), ("Bluetooth", bluetooth))
                if name == "Cable" and now.cable or name == "Bluetooth" and now.bluetooth or name in ("Wi-Fi", "Hotspot")]
        return self._open("Network", [
            *rows,
            self.choice("Choose a Wi-Fi", self.places),
            self.choice("Use the hotspot", turn, lambda: HOW[settings.hotspot][0]),
            self.choice("Back", self._to_settings),
        ], back=self._to_settings, update=update, width=800, focus=len(rows), tells=True)

    def _to_settings(self):
        self.screen.settings_panel("Network")
        return True

    # -- the Wi-Fis ----------------------------------------------------------------------------
    def places(self):
        self.screen.net.look()

        def rows():
            now, found = self.now, []
            if not now.radios:
                return [self.choice("Close" if self.brief else "Back", self._back)]
            order = sorted(now.places, key=lambda place: (readable(place.ssid) != now.wifi, readable(place.ssid) not in now.known, -place.signal))
            for place in order:
                how = "Connected" if readable(place.ssid) == now.wifi else "Saved" if readable(place.ssid) in now.known else "Needs a login" if place.lock == "other" else ""
                found.append(self.choice(readable(place.ssid), lambda place=place: self._chosen(place), lambda how=how: how, place.signal, bool(place.lock)))
            found.append(self.choice("Another Wi-Fi", self._another))
            if not now.can_look:
                found.append(self.choice("Look around again", self._pause))
            if self.brief:
                found.append(self.choice("Hotspot and cable", self.show))
            return [*found, self.choice("Close" if self.brief else "Back", self._back)]

        def update(panel):
            now = self.now
            self.screen.net.look()
            if not now.radios:
                line = "There is no Wi-Fi in this Raspberry Pi."
            elif now.busy:
                line = now.busy + "." * (1 + int(self.screen.time * 2) % 3)
            elif not now.places:
                line = "Looking for Wi-Fis" + "." * (1 + int(self.screen.time * 2) % 3) if now.can_look else "The hotspot has to pause for a moment to look for them."
            else:
                line = "" if now.can_look else "This list is from before the hotspot came on."
            panel.lines = (line,) if line else ()
            if (now.places, now.wifi, now.known, now.can_look) != update.seen:
                update.seen = now.places, now.wifi, now.known, now.can_look
                label = panel.choices[panel.focus].label
                panel.choices = rows()
                panel.focus = next((number for number, choice in enumerate(panel.choices) if choice.label == label), 0) if update.moved else 0
            update.moved = update.moved or panel.focus > 0

        update.seen, update.moved = None, False
        return self._open("Choose a Wi-Fi", rows(), back=self._back, update=update, width=800, tells=True)

    def _pause(self):
        """Phones lose the hotspot for some seconds, so this happens only when somebody wants it."""
        self.screen.net.look(pause=True)
        return True

    def _chosen(self, place):
        now, name = self.now, readable(place.ssid)
        if name == now.wifi or name in now.known:
            choices = [] if name == now.wifi else [self.choice("Join", lambda: self._join(place.ssid))]
            if place.lock and name != now.wifi:
                choices.append(self.choice("Type the password again", lambda: self._password(place.ssid)))
            choices += [self.choice("Forget this Wi-Fi", lambda: self._forget(place.ssid)), self.choice("Back", self.places)]
            return self._open(name, choices, back=self.places, update=lambda panel: None)
        if place.lock == "other":
            return self._open(name, [self.choice("Back", self.places)], ("It wants a user name or an old kind of key. Pi Home cannot do that.",), back=self.places, update=lambda panel: None, width=800)
        return self._password(place.ssid) if place.lock else self._join(place.ssid)

    def _join(self, ssid, password="", hidden=False):
        self.screen.net.join(ssid, password, hidden=hidden)
        return self._back()     # among the apps, the icon and a line at the top tell how it goes

    def _forget(self, ssid):
        self.screen.net.forget(ssid)
        return self.places()

    def _password(self, ssid, hidden=False):
        def done(text):
            if hidden and not text:
                self._join(ssid, hidden=True)
                return ""
            wrong = wrong_password(text)
            if not wrong:
                self._join(ssid, text, hidden)
            return wrong

        self.screen.keys = Keyboard(f"Password of {readable(ssid)}", done, self.places, secret=True)
        return True

    def _another(self):
        """One that hides its name."""
        def done(text):
            if not text.strip():
                return "Please type the name first."
            self._password(text, hidden=True)
            return ""

        self.screen.keys = Keyboard("Name of the Wi-Fi", done, self.places, button="Next", most=32)
        return True
