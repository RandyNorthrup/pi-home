"""The panels about the sound: how loud it is, and where it comes out."""

AUTOMATIC = "Automatic (TV)"
ICON = {"hdmi": "computer", "bluetooth": "bluetooth"}       # all others: a speaker


class Hearing:
    def __init__(self, screen, panel, choice):
        self.screen, self.panel, self.choice = screen, panel, choice
        self._back = None

    @property
    def sound(self):
        return self.screen.sound

    @property
    def there(self):
        return self.sound is not None and self.sound.there

    def loud(self):
        level, muted = self.sound.state
        return "Off" if muted else f"{level}%"

    def short(self):
        """For the row in the settings."""
        output = self.sound.now.current
        return f"{output.name}, {self.loud()}" if output else self.loud()

    def from_settings(self):
        def back():
            self.screen.settings_panel("Sound")
            return True

        return self.show(back)

    def from_corner(self):
        def back():
            self.screen.panel = None
            return True

        return self.show(back)

    def show(self, back=None, focus=0):
        self._back = back or self._back
        sound = self.sound

        def do(act):
            def act_and_stay():
                act()
                return True
            return act_and_stay

        def on():
            """One press too many at the volume must not make the whole room silent. So it only turns the sound on again."""
            if sound.state[1]:
                sound.mute()

        def place(share):
            sound.put(round(share * 20) * 5)

        def update(_panel):
            if not self.there:      # PipeWire has ended
                self._back()

        choices = [
            self.choice("Volume", do(on), self.loud, step=lambda by: sound.step(by * 5), share=lambda: 0 if sound.state[1] else sound.state[0] / 100, place=place),
            self.choice("Mute", do(sound.mute), lambda: "On" if sound.state[1] else "Off"),
            self.choice("Play through", self._outputs, lambda: sound.now.current.name if sound.now.current else ""),
            self.choice("Play a test sound", do(sound.test)),
            self.choice("Back", self._back),
        ]
        lines = ["In any app: hold the home button and press up or down."]
        if self.screen.watch is not None and self.screen.watch.watching:
            lines.append("A phone that shows this has a speaker button of its own.")
        self.screen.panel = self.panel("Sound", choices, tuple(lines), focus=focus, back=self._back, update=update, width=800)
        return True

    def _outputs(self):
        """The list of what there is. It stays, so that somebody can try one after the other."""
        sound = self.sound

        def use(node):
            def act():
                sound.use(node)
                return True
            return act

        def back():
            return self.show(focus=2)

        def rows():
            def how(node):
                return lambda: "Chosen" if (sound.chosen.node if sound.chosen else "") == node else ""

            return [self.choice(AUTOMATIC, use(""), how("")),
                    *(self.choice(output.name, use(output.node), how(output.node), icon=ICON.get(output.kind, "sound"), key=output.node) for output in sound.now.outputs),
                    self.choice("Play a test sound", lambda: sound.test() or True), self.choice("Back", back)]

        def update(panel):
            if not self.there:
                self._back()
                return
            if sound.now.current:
                panel.lines = (sound.line or f"The sound comes out of: {sound.now.current.name}",)
            nodes = [output.node for output in sound.now.outputs]
            if nodes != update.nodes:
                update.nodes, panel.choices = nodes, rows()
                panel.focus = min(panel.focus, len(panel.choices) - 1)

        update.nodes = [output.node for output in sound.now.outputs]
        self.screen.panel = self.panel("Play through", rows(), ("",), back=back, update=update, width=800)
        return True
