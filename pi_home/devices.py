"""The panels about Bluetooth: pairing a controller, headphones, a keyboard, a mouse or a phone."""

WHAT = {"pad": "Controller", "keyboard": "Keyboard", "mouse": "Mouse", "phone": "Phone", "sound": "Speaker or headphones", "computer": "Computer", "": ""}
ICON = {"pad": "pad", "keyboard": "keyboard", "mouse": "mouse", "phone": "phone", "sound": "sound", "computer": "computer", "": "bluetooth"}
HELP = (
    "Xbox: hold the small round button at the top until the X blinks fast.",
    "PlayStation: hold Share or Create together with the PS button.",
    "Nintendo: hold the small SYNC button at the top.",
    "Steam and 8BitDo: hold the button for pairing until the light blinks.",
    "Headphones, speakers: hold their button until a light blinks fast.",
    "Then choose it in the list. Its light stays on when it is done.",
)
LATE = "Films stay in time. In games you hear everything a moment late: that is how Bluetooth works."


class Devices:
    def __init__(self, screen, panel, choice):
        self.screen, self.panel, self.choice = screen, panel, choice
        self.back = None        # where the list leads back to. None: to the apps

    @property
    def now(self):
        return self.screen.radio.now

    def short(self):
        """For the row in the settings."""
        on = [device.name for device in self.now.devices if device.connected]
        return on[0] if len(on) == 1 else f"{len(on)} devices" if on else "Nothing connected"

    def _open(self, *words, **more):
        self.screen.panel = self.panel(*words, **more)
        self.screen.panel.update(self.screen.panel)
        return True

    def _dots(self):
        return "." * (1 + int(self.screen.time * 2) % 3)

    # -- the list ------------------------------------------------------------------------------
    def from_settings(self):
        def back():
            self.screen.settings_panel("Bluetooth")
            return True

        return self.show(back)

    def show(self, back=None):
        self.back = back
        return self._list()

    def _list(self):
        def rows():
            found = []
            for device in self.now.devices:
                how = f"Connected, {device.battery}%" if device.connected and device.battery is not None else "Connected" if device.connected else "Paired" if device.paired else WHAT[device.kind]
                found.append(self.choice(device.name, lambda device=device: self._chosen(device), lambda how=how: how, icon=ICON[device.kind], key=device.address))
            return [*found, self.choice("How to pair something", self._help), self.choice("Connect a phone", self._phone), self.choice("Back" if self.back else "Close", self._leave)]

        def update(panel):
            self.screen.radio.look()
            now = self.now
            if self._asked(now):
                return
            if now.typing:
                panel.lines = (f"Type {now.typing} on the new keyboard, and press Enter there.",)
            elif now.busy:
                panel.lines = (now.busy + self._dots(),)
            else:
                panel.lines = (now.note or f"Hold the pairing button of your device, then choose it here{self._dots()}",)
            before, update.seen = update.seen, now.devices
            if now.devices is not before and now.devices != before:     # comparing many devices takes time, so only after each look at them, and not in each frame
                chosen = panel.choices[panel.focus]
                panel.choices = rows()
                panel.focus = next((number for number, choice in enumerate(panel.choices) if (choice.key or choice.label) == (chosen.key or chosen.label)), 0) if update.moved else 0
            update.moved = update.moved or panel.focus > 0

        update.seen, update.moved = self.now.devices, False
        return self._open("Bluetooth", rows(), back=self._leave, update=update, width=860)

    def _leave(self):
        """What is going on ends first."""
        if self.now.busy:
            self.screen.radio.cancel()
            return self._list()
        return self.back() if self.back else False

    def _asked(self, now):
        """Whether BlueZ wants to know something. The panel for that is then open."""
        if not now.question:
            return False

        def answer(yes):
            def act():
                self.screen.radio.answer(yes)
                return self._list()
            return act

        def update(_panel):
            self.screen.radio.look()
            if not self.now.question:       # the other one has given up
                self._list()

        code = now.question
        self.screen.panel = self.panel(f"{code[:3]} {code[3:]}", [self.choice("Yes, pair them", answer(True)), self.choice("No", answer(False))],
                                       ("Does the other device show the same code?",), back=answer(False), update=update)
        return True

    def _chosen(self, device):
        radio = self.screen.radio
        if self.now.busy:
            return True
        if not device.paired:
            radio.pair(device.address)
            return True

        def then(act):
            def do():
                act(device.address)
                return self._list()
            return do

        first = self.choice("Disconnect", then(radio.disconnect)) if device.connected else self.choice("Connect", then(radio.connect))
        sound = device.kind == "sound"
        lines = ((LATE,) if sound else ()) if device.connected else ("It connects by itself as soon as somebody switches it on.",) if sound or device.kind == "pad" else ()
        return self._open(device.name, [first, self.choice("Forget it", then(radio.forget)), self.choice("Back", self._list)], lines,
                          back=self._list, update=lambda panel: radio.look(), width=800)

    def _help(self):
        return self._open("How to pair something", [self.choice("Back", self._list)], HELP, back=self._list, update=lambda panel: self.screen.radio.look(), width=900)

    # -- phones ------------------------------------------------------------------------------------
    def _phone(self):
        """A phone does the pairing itself, so it has to find the Raspberry Pi."""
        if self.now.busy:
            return True
        radio, before = self.screen.radio, {device.address for device in self.now.devices if device.paired}

        def stop():
            radio.show(False)
            return self._list()

        def update(panel):
            radio.look()
            now, way = self.now, self.screen.net.now.bluetooth
            if self._asked(now):
                return
            panel.lines = (f"Open Bluetooth in the settings of the phone, and choose {now.name}.", f"The phone can find it for {now.visible} more seconds.",
                           *((f"Once it is connected, it opens {way} without any Wi-Fi.",) if way else ()))
            if not now.visible or any(device.paired and device.address not in before for device in now.devices):
                self._list()

        radio.show(True)
        return self._open("Connect a phone", [self.choice("Stop", stop)], back=stop, update=update, width=860)
