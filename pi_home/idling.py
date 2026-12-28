"""The panel about what apps do while nobody is here."""

from .settings import OPTIONS

TITLE = "Work while nobody is here"
WIDE = 880
ABOUT = "Some apps have work that takes hours, such as making covers. They do it after ten minutes without a press, without a sound, and leave the TV alone. A press ends it."


class Idling:
    def __init__(self, screen, panel, choice):
        self.screen, self.panel, self.choice = screen, panel, choice

    @property
    def there(self):
        return self.screen.idle is not None and any(app.idle for app in self.screen.apps)

    def short(self):
        """For the row in the settings."""
        return self.screen.settings.idle.capitalize()

    def from_settings(self):
        settings = self.screen.settings

        def turn():
            settings.change(idle=next(option for option in OPTIONS["idle"] if option != settings.idle))
            return True

        def back():
            self.screen.settings_panel(TITLE)
            return True

        def update(panel):
            panel.lines = tuple(line for words in (self.screen.idle.state(), ABOUT) for line in self.screen.pen.lines(words, 23, WIDE - 80))

        self.screen.panel = self.panel(TITLE, [self.choice("Let apps work", turn, self.short), self.choice("Back", back)], back=back, update=update, width=WIDE)
        update(self.screen.panel)
        return True
