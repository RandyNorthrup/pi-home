"""Game controllers, keyboard and mouse, as plain words: "ok", "back", "left", "right", "up", "down".

"erase", "shift" and "done" only matter while somebody types with a controller. A
real keyboard then gives letters instead of words.
"""

import logging
from pathlib import Path
import re
import sys
import time

import pygame
from pygame._sdl2 import controller

log = logging.getLogger(__name__)

PADS = {
    pygame.CONTROLLER_BUTTON_A: "ok", pygame.CONTROLLER_BUTTON_B: "back", pygame.CONTROLLER_BUTTON_DPAD_LEFT: "left", pygame.CONTROLLER_BUTTON_DPAD_RIGHT: "right",
    pygame.CONTROLLER_BUTTON_DPAD_UP: "up", pygame.CONTROLLER_BUTTON_DPAD_DOWN: "down", pygame.CONTROLLER_BUTTON_START: "done",
    pygame.CONTROLLER_BUTTON_X: "erase", pygame.CONTROLLER_BUTTON_Y: "shift",
}
KEYS = {
    pygame.K_RETURN: "ok", pygame.K_KP_ENTER: "ok", pygame.K_SPACE: "ok", pygame.K_ESCAPE: "back", pygame.K_BACKSPACE: "back",
    pygame.K_LEFT: "left", pygame.K_RIGHT: "right", pygame.K_UP: "up", pygame.K_DOWN: "down", pygame.K_TAB: "right",
}
WAYS = {"left", "right", "up", "down"}
FIRST, AGAIN = 0.38, 0.13               # seconds until a held direction counts again
STUCK = 6.0                             # seconds after which nobody holds it any more: a wireless controller may be gone before it says that it has been let go
FULL = 32767
STICK = {pygame.CONTROLLER_AXIS_LEFTX: ("left", "right"), pygame.CONTROLLER_AXIS_LEFTY: ("up", "down")}
INPUTS = Path("/proc/bus/input/devices")
NOT_MICE = re.compile(r"controller|gamepad|joystick|dualsense|dualshock|playstation|xbox|valve|steam|nintendo|joy-?con", re.IGNORECASE)
REST = 3.0                              # seconds until a mouse that does not move is not shown any more


def has_mouse():
    """Whether there is a real mouse. Some controllers have a touchpad, or say that they are a mouse as well."""
    if sys.platform != "linux":
        return True
    try:
        blocks = INPUTS.read_text(encoding="utf-8", errors="replace").split("\n\n")
    except OSError:
        return True
    for block in blocks:
        name, kinds = re.search(r'Name="(.*)"', block), re.search(r"EV=([0-9a-f]+)", block)
        if re.search(r"Handlers=.*\bmouse\d", block) and kinds and int(kinds[1], 16) & 4 and not (name and NOT_MICE.search(name[1])):     # 4: it tells how far it has moved
            return True
    return False


class Pads:
    def __init__(self):
        self.pads, self.words, self._held, self._since = {}, [], {}, {}      # held: seconds until each direction counts again. since: for how long it has been held
        self._silent = {}                       # (controller, axis): where a stick was when its controller came, until it moves
        self.pointer, self.click, self.idle = None, False, 0.0
        self.moved = self._moved = False        # whether the mouse has moved in this frame, and since the last ``take``
        self._still = REST                      # seconds since it has moved
        self._mouse, self._checked = False, -1e9
        self.typing, self.letters = False, ""   # whether a text is wanted, and what a keyboard has typed since the last ``read``
        controller.init()

    def handle(self, event):
        kind = event.type
        if kind == pygame.CONTROLLERBUTTONDOWN:
            self._press(PADS.get(event.button), self._calls())
        elif kind == pygame.CONTROLLERBUTTONUP:
            self._held.pop(PADS.get(event.button), None)
        elif kind == pygame.KEYDOWN:
            letter = getattr(event, "unicode", "")
            if self.typing and letter and letter.isprintable():
                self.letters, self.idle = self.letters + letter, 0.0
            else:
                self._press("erase" if self.typing and event.key == pygame.K_BACKSPACE else KEYS.get(event.key), getattr(event, "mod", 0) & pygame.KMOD_GUI)
        elif kind == pygame.KEYUP:
            self._held.pop(KEYS.get(event.key), None)
            if event.key == pygame.K_BACKSPACE:
                self._held.pop("erase", None)
        elif kind in (pygame.FINGERDOWN, pygame.FINGERMOTION):      # a touch screen, or the page that shows the display
            wide, high = pygame.display.get_window_size()
            self.pointer, self.idle, self._moved, self._still = (event.x * wide, event.y * high), 0.0, True, REST       # a finger needs no pointer
            self.click = self.click or kind == pygame.FINGERDOWN
        elif kind in (pygame.MOUSEMOTION, pygame.MOUSEBUTTONDOWN):
            if getattr(event, "touch", False) or not self._has_mouse():     # with a desktop, a finger comes a second time as a mouse
                return
            if kind == pygame.MOUSEBUTTONDOWN and event.button in (4, 5):   # the wheel. The pointer has not moved, so what is below it does not matter
                self.idle = 0.0
                self.words.append("up" if event.button == 4 else "down")
                return
            self.pointer, self.idle, self._moved, self._still = event.pos, 0.0, True, 0.0
            if kind == pygame.MOUSEMOTION:
                return
            if event.button == 1:
                self.click = True
            elif event.button == 3:
                self.words.append("back")
        elif kind == pygame.CONTROLLERDEVICEADDED:
            self._plug(event.device_index)
        elif kind == pygame.CONTROLLERDEVICEREMOVED:
            pad = self.pads.pop(event.instance_id, None)
            self._silent = {(number, axis): place for (number, axis), place in self._silent.items() if number != event.instance_id}
            if pad is not None:
                pad.quit()      # pygame keeps its file open otherwise
            self._held.clear()

    def _has_mouse(self):
        now = time.monotonic()
        if now - self._checked > 2:
            self._mouse, self._checked = has_mouse(), now
        return self._mouse

    @property
    def pointing(self):
        """Whether the pointer is shown: only while somebody uses a mouse."""
        return self.pointer is not None and self._still < REST

    def _calls(self):
        """Whether somebody holds the home button."""
        return any(pad.get_button(pygame.CONTROLLER_BUTTON_GUIDE) for pad in self.pads.values())

    def _press(self, word, home=False):
        """``home``: the home button is down. A direction together with it is for the volume or lets a phone in (see button.py), and the focus stays where it is."""
        self.idle, self._still = 0.0, REST
        if word and not (home and word in WAYS):
            self.words.append(word)
            if word in WAYS or word == "erase":
                self._held[word] = -FIRST

    def _plug(self, index):
        try:
            pad = controller.Controller(index)
            number = pad.as_joystick().get_instance_id()
            if self.pads.setdefault(number, pad) is not pad:
                pad.quit()      # SDL tells about those that were there at the start twice
                return
            self._silent.update({(number, axis): pad.get_axis(axis) for axis in STICK})
            log.info("controller: %s", pad.name)
        except pygame.error as error:
            log.warning("cannot use a controller: %s", error)

    def _lean(self, axis):
        """How far the left stick leans that leans most, from -1 to 1.

        A controller that lies on the table says nothing until somebody touches it. Until then Linux has a 0 for its
        sticks, and for an Xbox controller at Bluetooth that is not the middle, but all the way to the left and up.
        """
        most = 0.0
        for number, pad in self.pads.items():
            place = pad.get_axis(axis)
            if self._silent.get((number, axis)) != place:
                self._silent.pop((number, axis), None)
                most = max(most, place / FULL, key=abs)
        return most

    def update(self, dt):
        """Repeat what is held, and let the left stick press directions."""
        self.idle += dt
        self._still += dt
        if self._calls():
            self._held.clear()
            return
        for axis, (less, more) in STICK.items():
            much = self._lean(axis)
            for word, push in (less, -much), (more, much):
                if push > 0.55 and ("stick", word) not in self._held:
                    self._press(word)
                    self._held.pop(word, None)
                    self._held["stick", word] = -FIRST
                elif push < 0.3:
                    self._held.pop(("stick", word), None)
        self._since = {held: self._since.get(held, 0.0) + dt for held in self._held}
        for held, long in self._since.items():
            self._held[held] += dt
            if self._held[held] >= AGAIN and long < STUCK:
                self._held[held], self.idle = 0.0, 0.0
                self.words.append(held[1] if isinstance(held, tuple) else held)

    def take(self):
        """(the words since the last call, whether the mouse has been clicked)"""
        news = self.words, self.click
        self.words, self.click = [], False
        self.moved, self._moved = self._moved, False
        return news

    def read(self):
        """The letters that a keyboard has typed since the last call."""
        news, self.letters = self.letters, ""
        return news

    @property
    def extra(self):
        """The buttons for "erase", "shift" and "done". A keyboard needs none."""
        if not self.pads:
            return ()
        return ("□", "△", "Options") if self.names[0] == "✕" else ("X", "Y", "Menu" if "Xbox" in self.names[2] else "Start")

    @property
    def names(self):
        """The buttons for ok, back and home, as the newest controller calls them."""
        if not self.pads:
            return "Enter", "Esc", "Windows key"
        name = next(reversed(self.pads.values())).name.lower()
        if any(word in name for word in ("ps3", "ps4", "ps5", "playstation", "dualshock", "dualsense", "sony")):
            return "✕", "○", "PS button"
        return "A", "B", "Home" if name.startswith("phone ") else "Steam button" if "steam" in name or "valve" in name else "Xbox button" if "xbox" in name else "home button"

    def close(self):
        self.pads.clear()
        controller.quit()
