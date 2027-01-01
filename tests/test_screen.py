"""The home screen itself, drawn into a hidden window."""

from dataclasses import replace
import os
from types import SimpleNamespace

import numpy as np
from PIL import Image
import pygame
import pytest

from pi_home import apps, bluetooth, devices, network, screen as module, sound
from pi_home.bluetooth import Device
from pi_home.connect import wrong_password
from pi_home.draw import Pen, far
from pi_home.gl import GLError, open_context
from pi_home.nm import Place
from pi_home.screen import EDGE, GAP, ROW, REST, SIDE, Screen
from pi_home.settings import Settings


@pytest.fixture()
def show(install):
    for number, color in enumerate(((250, 0, 0), (0, 250, 0), (0, 0, 250), (250, 250, 0), (250, 0, 250), (0, 250, 250))):
        Image.new("RGB", (64, 64), color).save(install(f"App {number}", cover="c.png", about="Something") / "c.png")
    shown = []

    def show(found=None, seconds=0.5, **options):
        try:
            screen = Screen(apps.find() if found is None else found, Settings(), hidden=True, **options)
        except (pygame.error, GLError, OSError) as error:
            if os.environ.get("PI_HOME_NEEDS_GL"):
                raise
            pytest.skip(f"no OpenGL ES 2: {error}")
        shown.append(screen)
        run(screen, seconds)
        return screen

    yield show
    for screen in shown:
        screen.close()


def test_the_first_picture_does_not_wait_for_all_covers(show, monkeypatch):
    ready, read = {}, []
    real = module.cover
    monkeypatch.setattr(module, "cover", lambda app: read.append(app.id) or real(app))
    screen = show(pictures=ready, focus="app-3", seconds=0)
    assert read == ["app-3"] and [image is not None for image in screen.covers] == [False, False, False, True, False, False]
    run(screen, 0.2)
    assert len(read) == 1, "it gets bright without a stop"
    screen.shown = 1.0
    seen, places = look(screen), [int(screen._tile_x(number)) for number in (1, 3)]
    assert seen[ROW, places[0]].min() > 200 and seen[ROW, places[1]].tolist() == [250, 250, 0], "a plain tile for the others"
    run(screen, 0.2)
    assert sorted(read) == [f"app-{number}" for number in range(6)] and set(read[1:3]) == {"app-2", "app-4"} and all(screen.covers), "the nearest ones first"
    screen.close()
    screen = show(pictures=ready, seconds=0)
    assert len(read) == 6 and all(screen.covers), "after an app they are all there at once"
    screen.shown = 1.0
    assert look(screen)[ROW, EDGE + SIDE // 2].tolist() == [250, 0, 0]


def test_covers_of_apps_that_are_gone_or_changed_are_not_kept(show):
    ready = {}
    screen = show(pictures=ready)
    Image.new("RGB", (64, 64), (9, 200, 90)).save(screen.apps[0].cover)
    os.utime(screen.apps[0].cover, (1, 1))
    screen.renew(screen.apps[:2])
    run(screen, 0.5)
    assert len(ready) == 2 == len(screen.covers) and look(screen)[ROW, EDGE + SIDE // 2].tolist() == [9, 200, 90]


@pytest.mark.parametrize("size", [(301, 64), (300, 65), (60, 60)])
def test_the_frame_of_a_choice_is_made_of_mirror_images(size):
    pen, found = object.__new__(Pen), []
    pen._rings, pen._ringed, pen._used, pen._add = {}, [], 0, lambda *_: None
    pen.image = lambda pixels: found.append(pixels) or SimpleNamespace(width=pixels.shape[1], height=pixels.shape[0])
    wide, high, radius, thick, glow, much = *size, 14, 4.0, 8.0, 14
    pen.ring(0, 0, wide, high, radius, [(255, 255, 255)] * 4, thick=thick, glow=glow)
    out = far(wide + 2 * much, high + 2 * much, wide, high, radius)
    line = np.clip(out + 0.5, 0, 1) * np.clip(thick + 0.5 - out, 0, 1)
    shine = np.clip(out + 0.5, 0, 1) * np.exp(-np.maximum(out - thick, 0) / glow * 3) * 0.45 * np.clip((much - out) / 4, 0, 1)
    np.testing.assert_array_equal(found[0], (np.maximum(line, shine) * 255).astype(np.uint8))


def run(screen, seconds, *events):
    for _ in range(max(1, round(seconds * 60))):
        screen.frame(1 / 60, events)
        screen.pen.finish()
        events = ()


def press(screen, *keys):
    for key in keys:
        run(screen, 0.02, SimpleNamespace(type=pygame.KEYDOWN, key=getattr(pygame, f"K_{key}")), SimpleNamespace(type=pygame.KEYUP, key=getattr(pygame, f"K_{key}")))


def look(screen):
    screen.frame(1 / 60)
    seen = screen.pen.screenshot().astype(int)
    assert screen.pen.gl.glGetError() == 0
    screen.pen.finish()
    return seen


def near(pixel, color, by=6):
    return np.abs(pixel - color).max() <= by


def test_the_apps_lie_in_a_row(show):
    screen = show()
    seen = look(screen)
    for number, color in enumerate(((250, 0, 0), (0, 250, 0), (0, 0, 250))):
        assert near(seen[ROW, round(EDGE + SIDE / 2 + number * (SIDE + GAP))], color)
    assert near(seen[30, 400], (239, 239, 241)) and near(seen[ROW - SIDE // 2 + 2, EDGE + SIDE + GAP + 2], (239, 239, 241), 40), "round corners"
    ring = seen[ROW - SIDE // 2 - 9, EDGE + SIDE // 2]
    assert ring[2] > 180 and ring[0] < 90, "the first one is chosen"


def test_going_through_the_row_and_starting_one(show):
    screen = show()
    press(screen, "LEFT")
    assert screen.at == 0
    press(screen, *["RIGHT"] * 9)
    run(screen, 1)
    assert screen.at == 5 and EDGE < screen._tile_x(5) + SIDE / 2 <= 1280 - EDGE + 1, "the last one is in the picture"
    press(screen, "RETURN")
    assert screen.result is None
    run(screen, 0.3)
    press(screen, "LEFT")
    run(screen, 0.4)
    assert screen.result[0] == "start" and screen.result[1].name == "App 5"
    assert look(screen).max() < 5, "it leaves a black display"


def test_the_picture_of_the_app_while_it_loads(show):
    screen = show()
    press(screen, "RETURN")
    run(screen, 0.8)
    for _ in range(40):
        screen.wait(1 / 30)
        seen = screen.pen.screenshot().astype(int)
        screen.pen.finish()
    assert near(seen[330, 640], (250, 0, 0)) and seen[:, :300].max() < 5 and seen[532, 600:680].max() > 60


def test_a_controller(show, monkeypatch):
    screen = show()
    pad = SimpleNamespace(name="Xbox Wireless Controller", axes={}, down=set(), as_joystick=lambda: SimpleNamespace(get_instance_id=lambda: 3))
    pad.get_axis, pad.get_button = lambda axis: pad.axes.get(axis, 700), lambda button: button in pad.down
    closed = []
    pad.quit = lambda: closed.append("pad")
    again = SimpleNamespace(name=pad.name, as_joystick=pad.as_joystick, quit=lambda: closed.append("the second one"))
    given = [again, pad]
    monkeypatch.setattr("pi_home.pads.controller.Controller", lambda _index: given.pop())
    for _ in range(2):      # SDL tells about those that were there at the start twice
        run(screen, 0.05, SimpleNamespace(type=pygame.CONTROLLERDEVICEADDED, device_index=0))
    assert closed == ["the second one"] and list(screen.pads.pads.values()) == [pad]
    assert screen.pads.names == ("A", "B", "Xbox button")
    run(screen, 0.05, SimpleNamespace(type=pygame.CONTROLLERBUTTONDOWN, button=pygame.CONTROLLER_BUTTON_DPAD_RIGHT))
    assert screen.at == 1
    run(screen, 0.75)
    assert screen.at >= 3, "holding it repeats"
    run(screen, 0.05, SimpleNamespace(type=pygame.CONTROLLERBUTTONUP, button=pygame.CONTROLLER_BUTTON_DPAD_RIGHT))
    run(screen, 0.05, SimpleNamespace(type=pygame.CONTROLLERBUTTONDOWN, button=pygame.CONTROLLER_BUTTON_DPAD_RIGHT))
    run(screen, 6.2)
    screen.at = 1
    run(screen, 0.5)
    assert screen.at == 1, "a controller that has gone while a button was down does not press it forever"
    run(screen, 0.05, SimpleNamespace(type=pygame.CONTROLLERBUTTONUP, button=pygame.CONTROLLER_BUTTON_DPAD_RIGHT))
    screen.at = 4
    at = screen.at
    pad.axes[pygame.CONTROLLER_AXIS_LEFTX] = -30000
    run(screen, 0.1)
    assert screen.at == at - 1
    pad.axes.clear()
    pad.name = "DualSense Wireless Controller"
    run(screen, 0.1)
    assert screen.pads.names[2] == "PS button" and screen.at == at - 1
    pad.name = "Valve Steam Deck Controller"
    assert screen.pads.names == ("A", "B", "Steam button")
    run(screen, 0.05, SimpleNamespace(type=pygame.CONTROLLERDEVICEREMOVED, instance_id=3))
    assert screen.pads.names[0] == "Enter" and closed[1:] == ["pad"], "otherwise its file stays open for good"


def test_settings_power_and_the_codes_for_phones(show):
    screen = show()
    press(screen, "DOWN", "RIGHT", "RETURN")
    assert screen.panel.title == "Settings"
    press(screen, "RETURN")
    assert Settings().theme == "dark" and screen.panel and near(look(screen)[10, 10] / 0.55, (41, 41, 44), 8)
    press(screen, "DOWN", "RETURN")
    assert Settings().saver == 10
    press(screen, "RETURN", "RETURN")
    assert Settings().saver == 3
    press(screen, "DOWN", "RETURN")
    assert Settings().start == "last"
    press(screen, "ESCAPE")
    assert screen.panel is None
    press(screen, "LEFT", "RETURN")
    assert screen.panel.title == "Choose with a phone"
    seen = look(screen)[262 - 100:262 + 140, 540:740]
    assert (seen.min(2) > 250).mean() > 0.3 and (seen.max(2) < 5).mean() > 0.2, "a code"
    press(screen, "RETURN", "LEFT", "RETURN")
    assert screen.panel.title == "Power" and screen.result is None
    press(screen, "UP", "RETURN")
    assert screen.panel is None and screen.result is None, "cancel"
    press(screen, "RETURN", "RETURN")
    assert screen.result == ("power", "poweroff")


def test_work_while_nobody_is_here_says_what_it_has_done_and_can_be_turned_off(show, install):
    title, idle = "Work while nobody is here", SimpleNamespace(state=lambda: "Last night, Worker made 34 covers.")
    screen = show(idle=idle)
    screen.settings_panel()
    assert title not in [choice.label for choice in screen.panel.choices], "no app has such work"
    install("Worker", idle=["python3", "work.py"])
    screen.renew(apps.find())
    screen.settings_panel(title)
    row = screen.panel.choices[screen.panel.focus]
    assert row.label == title and row.value() == "On"
    press(screen, "RETURN")
    assert screen.panel.title == title and screen.panel.lines[0] == "Last night, Worker made 34 covers."
    press(screen, "RETURN")
    assert screen.panel.choices[0].value() == "Off" and Settings().idle == "off" and screen.panel.title == title
    press(screen, "ESCAPE")
    assert screen.panel.title == "Settings" and screen.panel.choices[screen.panel.focus].label == title and row.value() == "Off"


def test_the_mouse(show):
    screen = show()

    def point(x, y, click=0):
        events = [SimpleNamespace(type=pygame.MOUSEMOTION, pos=(x, y))]
        run(screen, 0.05, *events, *([SimpleNamespace(type=pygame.MOUSEBUTTONDOWN, pos=(x, y), button=click)] if click else []))

    point(round(screen._tile_x(2)), ROW)
    assert screen.at == 2 and screen.leaving is None
    point(round(screen._round_x(2)), 548, 1)
    assert screen.panel.title == "Power"
    _, (x, y, _, _) = screen._rows(screen.panel)[2]
    point(round(x), round(y), 1)
    assert screen.panel is None and screen.result is None
    point(round(screen._tile_x(1)), ROW, 1)
    assert screen.leaving[0].name == "App 1"


def test_the_arrow_of_the_system_is_never_shown(show):
    show()
    assert not pygame.mouse.get_visible()


def test_the_pointer_is_only_there_with_a_mouse(show, monkeypatch, tmp_path):
    there = []
    monkeypatch.setattr("pi_home.pads.has_mouse", lambda: bool(there))
    screen = show()
    middle = round(screen._tile_x(2))
    before = look(screen)[ROW - 40:ROW + 40, middle - 40:middle + 40]
    motion = SimpleNamespace(type=pygame.MOUSEMOTION, pos=(middle, ROW))
    run(screen, 0.05, motion)
    assert screen.at == 0 and not screen.pads.pointing and (look(screen)[ROW - 40:ROW + 40, middle - 40:middle + 40] == before).all(), "a touchpad of a controller is no mouse"
    run(screen, 0.05, SimpleNamespace(type=pygame.FINGERMOTION, x=middle / 1280, y=ROW / 720))
    assert screen.at == 2 and not screen.pads.pointing, "a finger chooses, without a pointer"
    there.append("mouse")
    screen.pads._checked = -1e9
    run(screen, 0.05, motion)
    assert screen.pads.pointing and (look(screen)[ROW - 40:ROW + 40, middle - 40:middle + 40] != before).any()
    press(screen, "LEFT")
    assert screen.at == 1 and not screen.pads.pointing, "a mouse that lies still does not take the focus back"


DEVICES = """I: Bus=0003 Vendor=045e
N: Name="Microsoft Xbox Series S|X Controller"
H: Handlers=kbd event1 js0
B: EV=20000b

I: Bus=0005 Vendor=054c
N: Name="DualSense Wireless Controller Touchpad"
H: Handlers=mouse1 event7
B: EV=b

I: Bus=0003 Vendor=28de
N: Name="Valve Software Steam Controller"
H: Handlers=mouse2 event8
B: EV=17

I: Bus=0000 Vendor=0000
N: Name="vc4-hdmi"
H: Handlers=kbd event2
B: EV=100017
"""


def test_what_counts_as_a_mouse(monkeypatch, tmp_path):
    from pi_home import pads
    monkeypatch.setattr(pads.sys, "platform", "linux")
    monkeypatch.setattr(pads, "INPUTS", tmp_path / "devices")
    assert pads.has_mouse(), "nobody knows"
    pads.INPUTS.write_text(DEVICES)
    assert not pads.has_mouse()
    pads.INPUTS.write_text(DEVICES + '\nN: Name="Logitech USB Optical Mouse"\nH: Handlers=mouse3 event9\nB: EV=17\n')
    assert pads.has_mouse()


def test_a_message_and_the_app_that_was_on(show):
    screen = show(focus="app-3", message="App 3 has stopped because of an error.")
    assert screen.at == 3 and screen.panel.lines
    press(screen, "RETURN")
    assert screen.panel is None


def test_nothing_is_installed(show):
    screen = show([])
    press(screen, "UP", "LEFT", "RETURN", "ESCAPE", "ESCAPE")
    assert screen.leaving is None and screen.row == 1 and look(screen).std() > 5


def test_the_screen_saver_moves_is_dark_and_the_first_press_only_ends_it(show):
    screen = show()
    screen.known_time = lambda: (0, 5)
    assert screen.settings.saver == 3 and look(screen).mean() > 150
    bright = np.zeros((720, 1280), int)
    for moment in range(60):    # half an hour
        screen.pads.idle = 3 * 60 + 12 + moment * 29.7
        seen = look(screen)
        assert seen.mean() < 25, "never much light"
        bright += seen.max(2) > 50
    assert (bright > 0).mean() > 0.5, "it goes everywhere"
    assert bright.max() < 25, "no place stays bright"
    screen.pads.idle = 3 * 60 + 2 + REST
    assert look(screen).max() == 0, "after a long while there is no light at all"
    press(screen, "RIGHT")
    run(screen, 0.3)
    assert screen.at == 0 and look(screen).max() > 230
    press(screen, "RIGHT")
    assert screen.at == 1


def test_the_screen_saver_fades_in_and_a_phone_may_start_an_app_meanwhile(show):
    screen = show()
    screen.pads.idle = 3 * 60 + 1
    assert 60 < look(screen).max() < 200
    screen.pads.idle = 3 * 60 + 60
    look(screen)
    screen.start(screen.apps[2])
    run(screen, 0.7)
    assert screen.result == ("start", screen.apps[2])


def test_the_clock_is_shown_only_if_it_is_right(show):
    screen = show()
    assert screen.known_time == network.clock
    screen.known_time = lambda: None
    assert not screen.clock() and screen.corner.places()[-1][1] == 1200, "the icons have its place"
    screen.known_time = lambda: (0, 5)
    assert screen.clock() == "12:05 AM" and screen.corner.places()[-1][1] < 1100 and look(screen)[40:76, 1130:1240].std() > 1


# -- the network ------------------------------------------------------------------------------
class Net:
    """Knows a network that does not exist, and remembers what it was asked for."""

    def __init__(self, **facts):
        self.asked, self.settings = [], Settings()
        self.now = network.Now(**{"ready": True, "radios": 2, "cable": "off", "hotspot": True, "ssid": "Pi Home", "password": "EXAMPLE234", "places": (
            Place("Home", 90, "password", 6), Place("Caf\u00e9", 60, "", 1), Place("Work", 40, "other", 11), Place("Old", 30, "password", 11)), "known": frozenset({"Old"}), **facts})

    def change(self, **facts):
        self.now = replace(self.now, **facts)

    def join(self, ssid, password="", *, hidden=False):
        self.asked.append(("join", ssid, password, hidden))

    def forget(self, ssid):
        self.asked.append(("forget", ssid))

    def choose(self, how):
        self.settings.change(hotspot=how)
        self.asked.append(("choose", how))

    def look(self, *, pause=False):
        if pause:
            self.asked.append(("pause",))


def labels(screen):
    return [choice.label for choice in screen.panel.choices]


def go(screen, label):
    """Choose a row of the panel with the keys."""
    for _ in range(len(screen.panel.choices) + 1):
        if screen.panel.choices[screen.panel.focus].label == label:
            press(screen, "RETURN")
            return
        press(screen, "DOWN")
    raise AssertionError((label, labels(screen)))


def letters(screen, text):
    run(screen, 0.02, *(SimpleNamespace(type=pygame.KEYDOWN, key=0, unicode=letter) for letter in text))


@pytest.fixture()
def wifis(show):
    """The list of Wi-Fis on the display."""
    screen = show(net=Net())
    screen.settings = screen.net.settings
    screen.settings_panel()
    go(screen, "Network")
    go(screen, "Choose a Wi-Fi")
    return screen


def test_how_the_network_is(show):
    net = Net()
    screen = show(net=net)
    screen.settings = net.settings
    screen.settings_panel()
    assert screen.panel.choices[3].value() == "Hotspot"
    go(screen, "Network")
    assert [(choice.label, choice.value()) for choice in screen.panel.choices[:3]] == [("Cable", "Not plugged in"), ("Wi-Fi", "Not connected"), ("Hotspot", "On, called Pi Home")]
    assert screen.panel.choices[screen.panel.focus].label == "Choose a Wi-Fi", "the first row that does something"
    go(screen, "Use the hotspot")
    press(screen, "RETURN", "RETURN")
    assert net.asked == [("choose", "always"), ("choose", "never"), ("choose", "automatic")]
    press(screen, "DOWN", "DOWN", "DOWN")
    assert screen.panel.choices[screen.panel.focus].act, "rows that only tell something are skipped"
    net.change(cable="on", cable_address="192.168.1.9", wifi="Home", wifi_address="192.168.1.20", guests=1, busy="Joining Home")
    run(screen, 0.05)
    assert [choice.value() for choice in screen.panel.choices[:3]] == ["192.168.1.9", "Home, 192.168.1.20", "On, 1 phone in it"] and "Joining Home" in screen.panel.lines[0]
    press(screen, "ESCAPE")
    assert screen.panel.title == "Settings" and screen.panel.choices[3].value() == "Home"


def test_without_its_part_of_the_installer_the_row_only_tells_the_address(show):
    screen = show()
    screen.settings_panel("Network")
    press(screen, "RETURN")
    assert screen.panel.title == "Settings"


def test_joining_with_the_keyboard_on_the_display(wifis):
    screen, net = wifis, wifis.net
    assert labels(screen) == ["Old", "Home", "Caf\u00e9", "Work", "Another Wi-Fi", "Back"], "what it knows comes first"
    go(screen, "Home")
    assert screen.keys.title == "Password of Home"
    press(screen, "RETURN", "RIGHT", "RIGHT", "RETURN")
    assert screen.keys.text == "qe"
    press(screen, "DOWN", "DOWN", "DOWN", "LEFT", "LEFT", "LEFT", "LEFT")
    for word in "shift", "shift", "erase":
        screen._obey(word)
    assert screen.keys.text == "q" and not screen.keys.capitals
    screen._obey("done")
    assert "at least 8" in screen.keys.wrong and not net.asked
    letters(screen, "wertzuI ")
    assert screen.keys.text == "qwertzuI " and not screen.keys.wrong
    press(screen, "RETURN")
    assert net.asked == [("join", "Home", "qwertzuI ", False)] and screen.keys is None and screen.panel.title == "Network"


def test_a_password_can_be_hidden_and_shown(wifis):
    screen = wifis
    go(screen, "Home")
    letters(screen, "secret")
    seen = look(screen)
    run(screen, 1.2)
    assert (look(screen) != seen)[150:210].any(), "the newest letter can be read for a moment"
    hidden = look(screen)[150:210]
    keys = screen.keys.rows()
    x = next(middle for label, _, middle, _ in keys[-1] if label == "Show")
    screen.keys.point(x, screen.keys._y(4), 1)
    assert not screen.keys.secret and (look(screen)[150:210] != hidden).any()
    press(screen, "ESCAPE")
    assert screen.keys is None and screen.panel.title == "Choose a Wi-Fi" and not screen.net.asked


def test_marks_and_capitals():
    from pi_home.keys import Keyboard
    typed = []
    keys = Keyboard("Name", typed.append, print, most=5)
    keys.obey("shift")
    keys.obey("ok")
    assert keys.text == "Q"
    keys._press("marks")
    offered = {act for row in keys.rows() for _, act, _, _ in row} | {act for act in "Q"}
    keys._press("marks")
    keys.capitals = True
    offered |= {act for row in keys.rows() for _, act, _, _ in row}
    keys.capitals = False
    offered |= {act for row in keys.rows() for _, act, _, _ in row}
    assert not {chr(number) for number in range(32, 127)} - offered, "every letter that a password may have"
    for row in keys.rows():
        assert all(200 - 60 < x - width / 2 and x + width / 2 < 1280 - 140 for _, _, x, width in row)
    keys.type("abcdefg")
    keys.obey("done")
    assert typed == ["Qabcd"]


def test_open_saved_and_impossible_ones(wifis):
    screen, net = wifis, wifis.net
    go(screen, "Caf\u00e9")
    assert net.asked.pop() == ("join", "Caf\u00e9", "", False)
    go(screen, "Choose a Wi-Fi")
    go(screen, "Old")
    assert labels(screen) == ["Join", "Type the password again", "Forget this Wi-Fi", "Back"]
    press(screen, "RETURN")
    assert net.asked.pop() == ("join", "Old", "", False)
    go(screen, "Choose a Wi-Fi")
    go(screen, "Old")
    go(screen, "Forget this Wi-Fi")
    assert net.asked.pop() == ("forget", "Old") and screen.panel.title == "Choose a Wi-Fi"
    go(screen, "Work")
    assert labels(screen) == ["Back"] and "cannot do that" in screen.panel.lines[0]


def test_a_hidden_wifi(wifis):
    screen = wifis
    go(screen, "Another Wi-Fi")
    press(screen, "TAB")
    screen._obey("done")
    assert "name" in screen.keys.wrong
    letters(screen, "Secret")
    press(screen, "RETURN")
    assert screen.keys.title == "Password of Secret"
    letters(screen, "12345678")
    press(screen, "RETURN")
    assert screen.net.asked == [("join", "Secret", "12345678", True)]


def test_a_long_list_and_a_busy_radio(wifis):
    screen, net = wifis, wifis.net
    go(screen, "Another Wi-Fi")
    press(screen, "ESCAPE")
    net.change(places=tuple(Place(f"Wi-Fi {number}", 90 - number, "password") for number in range(20)), can_look=False, radios=1)
    run(screen, 0.05)
    assert labels(screen)[-2:] == ["Look around again", "Back"] and "before the hotspot" in screen.panel.lines[0]
    press(screen, *["DOWN"] * 12)
    seen = [number for number, _ in screen._rows(screen.panel)]
    assert screen.panel.focus in seen and len(seen) == 6 and 0 not in seen
    go(screen, "Look around again")
    assert net.asked == [("pause",)]
    net.change(places=())
    run(screen, 0.05)
    assert "pause" in screen.panel.lines[0]


def test_the_codes_follow_the_network(show):
    net = Net()
    screen = show(net=net)
    screen._phone()
    assert len(screen.panel.codes) == 2 and not screen.panel.lines
    net.change(wifi="Home", wifi_address="192.168.1.20")
    run(screen, 0.05)
    assert [below for _, _, below in screen.panel.codes] == ["192.168.1.20:8080", "Pi Home", "192.168.4.1"] and "Home only needs the first" in screen.panel.lines[0]
    look(screen)
    net.change(wifi_address="192.168.1.77")
    run(screen, 0.05)
    assert screen.panel.codes[0][1:] == ("http://192.168.1.77:8080", "192.168.1.77:8080"), "a new address gets a new code"
    net.change(hotspot=False)
    run(screen, 0.05)
    assert len(screen.panel.codes) == len(screen.panel.images) == 1 and "same Wi-Fi: Home" in screen.panel.lines[0]
    seen = look(screen)[262 - 100:262 + 140, 540:740]
    assert (seen.max(2) < 5).mean() > 0.2, "one code in the middle"


# -- the icons in the corner --------------------------------------------------------------------
def test_the_icon_of_the_wifi_shows_how_strong_it_is_and_opens_the_list(show):
    net = Net(hotspot=False)
    screen = show(net=net)
    screen.known_time = lambda: None
    dark = []
    net.change(wifi="Home", wifi_address="192.168.1.20")
    for signal, color in ((5, (208, 40, 36)), (40, (214, 96, 0)), (60, (184, 134, 0)), (90, (0, 142, 84))):
        net.change(signal=signal)
        x = round(screen.corner.places()[-1][1])
        dark.append(int((np.abs(look(screen)[36:80, x - 22:x + 22] - color).max(2) < 12).sum()))
    assert dark == sorted(set(dark)) and dark[0] > 5, "one arc more each time, in the color for it"
    net.change(level=-55)
    press(screen, "UP")
    assert screen.row == -1 and screen.corner.mark[1] == "Wi-Fi: Home, strong (\N{MINUS SIGN}55 dBm)" and look(screen)[114, 1100:1220].std() > 5
    press(screen, "RETURN")
    assert screen.panel.title == "Choose a Wi-Fi"
    go(screen, "Caf\u00e9")
    assert net.asked == [("join", "Caf\u00e9", "", False)] and screen.panel is None, "the icon and the line at the top tell the rest"
    net.change(busy="Joining Caf\u00e9")
    run(screen, 0.1)
    assert screen.news[0] == "Joining Caf\u00e9" and screen.corner.mark[1].startswith("Joining")
    net.change(busy="", wifi="", wifi_address="", signal=0)
    assert screen.corner.mark[1] == "Wi-Fi: not connected"
    press(screen, "RETURN", "ESCAPE")
    assert screen.panel is None and screen.row == -1
    press(screen, "RETURN")
    go(screen, "Home")
    letters(screen, "12345678")
    press(screen, "RETURN")
    assert net.asked.pop() == ("join", "Home", "12345678", False) and screen.panel is None and screen.keys is None
    press(screen, "RETURN")
    go(screen, "Hotspot and cable")
    assert screen.panel.title == "Network"
    press(screen, "ESCAPE", "ESCAPE", "DOWN")
    assert screen.panel is None and screen.row == 0


def test_all_icons_and_the_mouse_can_choose_them(show):
    net = Net(cable="on", cable_address="192.168.1.9", guests=2)
    screen = show(net=net, radio=Radio(Device("AA", "Xbox Wireless Controller", "pad", paired=True, connected=True)))
    assert [(name, said) for name, said, _ in screen.corner.marks()] == [
        ("hotspot", "Hotspot Pi Home: 2 phones connected"), ("bluetooth", "Bluetooth: Xbox Wireless Controller"), ("network", "Cable: 192.168.1.9")]
    press(screen, "UP", *["LEFT"] * 3)
    assert screen.corner.chosen == "hotspot"
    x = round(screen.corner.places()[0][1])
    green = (np.abs(look(screen)[36:80, x - 22:x + 22] - (0, 142, 84)).max(2) < 12).sum()
    net.change(cable="off", guests=0)
    waiting = (np.abs(look(screen)[36:80, x - 22:x + 22] - (0, 142, 84)).max(2) < 12).sum()
    assert green > 100 > 5 > waiting and screen.corner.mark[1] == "Hotspot Pi Home: ready, no phone connected", "it shows whether a phone is there"
    net.change(hotspot=False)
    look(screen)
    assert screen.corner.mark[:2] == ("network", "Wi-Fi: not connected"), "without a hotspot there is no icon for it"
    press(screen, "RIGHT", "RIGHT")
    assert screen.corner.chosen == "network"
    x = round(next(middle for mark, middle in screen.corner.places() if mark[0] == "bluetooth"))
    run(screen, 0.05, SimpleNamespace(type=pygame.MOUSEMOTION, pos=(x, 58)), SimpleNamespace(type=pygame.MOUSEBUTTONDOWN, pos=(x, 58), button=1))
    assert screen.panel.title == "Bluetooth"


def test_without_its_part_of_the_installer_the_icon_says_so(show):
    screen = show()
    press(screen, "UP", "RETURN")
    assert screen.panel.title == "Network" and "does not look after" in screen.panel.lines[0]


# -- Bluetooth ------------------------------------------------------------------------------------
class Radio:
    """Knows devices that do not exist, and remembers what it was asked for."""

    def __init__(self, *devices, **facts):
        self.asked, self.now = [], bluetooth.Now(**{"there": True, "name": "Pi", "devices": devices, **facts})

    def change(self, **facts):
        self.now = replace(self.now, **facts)

    def watch(self):
        pass

    cancel = watch

    def look(self, search=True):
        self.searches = search

    def __getattr__(self, name):
        if name.startswith("_"):
            raise AttributeError(name)
        return lambda *words: self.asked.append((name, *words))


PAD, KEYS = Device("AA", "Xbox Wireless Controller", "pad"), Device("BB", "Keyboard K380", "keyboard")


def test_pairing_a_controller(show):
    radio = Radio()
    screen = show(net=Net(), radio=radio)
    press(screen, "UP", "LEFT", "RETURN")
    assert labels(screen) == ["How to pair something", "Connect a phone", "Close"] and "pairing button" in screen.panel.lines[0]
    radio.change(devices=(KEYS,))
    run(screen, 0.05)
    radio.change(devices=(PAD, KEYS))
    run(screen, 0.05)
    assert screen.panel.focus == 0 and screen.panel.choices[0].value() == "Controller", "the controller is on top, and chosen"
    press(screen, "DOWN")
    radio.change(devices=(PAD, Device("CC", "Keyboard K380", "keyboard"), KEYS))
    run(screen, 0.05)
    assert screen.panel.focus == 2, "the same one stays chosen, also beside another one with its name"
    go(screen, PAD.name)
    assert radio.asked == [("pair", "AA")]
    radio.change(busy="Pairing Xbox Wireless Controller")
    look(screen)
    press(screen, "RETURN")
    assert len(radio.asked) == 1 and screen.panel.lines[0].startswith("Pairing"), "one at a time"
    press(screen, "ESCAPE")
    assert screen.panel.title == "Bluetooth", "that only ends the pairing"
    on = replace(PAD, paired=True, connected=True, battery=80)
    radio.change(busy="", note="Xbox Wireless Controller is connected.", devices=(on, KEYS))
    run(screen, 0.05)
    assert screen.panel.lines == ("Xbox Wireless Controller is connected.", devices.LOOKS) and screen.panel.choices[0].value() == "Connected, 80%"
    go(screen, PAD.name)
    assert labels(screen) == ["Disconnect", "Forget it", "Back"]
    go(screen, "Forget it")
    assert radio.asked.pop() == ("forget", "AA") and screen.panel.title == "Bluetooth"
    radio.change(devices=(replace(on, connected=False),), note="")
    run(screen, 0.05)
    go(screen, PAD.name)
    assert "switches it on" in screen.panel.lines[0]
    press(screen, "RETURN")
    assert radio.asked.pop() == ("connect", "AA")
    go(screen, "How to pair something")
    assert len(screen.panel.lines) == 6 and look(screen).std() > 5
    press(screen, "RETURN", "ESCAPE")
    assert screen.panel is None and screen.row == -1


def test_headphones(show):
    radio = Radio()
    screen = show(net=Net(), radio=radio)
    box = Device("EE", "My Headphones", "sound", paired=True)
    radio.change(devices=(box,))
    press(screen, "UP", "LEFT", "RETURN")
    go(screen, box.name)
    assert "switches it on" in screen.panel.lines[0]
    press(screen, "ESCAPE")
    radio.change(devices=(replace(box, connected=True),))
    run(screen, 0.05)
    go(screen, box.name)
    assert screen.panel.lines == (devices.LATE,) and look(screen).std() > 5, "only here, and not at each start"
    assert labels(screen) == ["Disconnect", "Forget it", "Back"], "without PipeWire there is nothing to play it"


def test_the_test_sound_of_headphones(show):
    box = Device("EE", "Evening Star", "sound", paired=True, connected=True)
    radio = Radio(box, quiet=True)
    screen = show(net=Net(), radio=radio)
    noise = screen.sound = Loud(screen.settings)
    press(screen, "UP", "LEFT", "RETURN")
    assert labels(screen) == [box.name, "Look for new devices", "How to pair something", "Connect a phone", "Close"] and "does not stutter" in screen.panel.lines[0] and radio.searches
    press(screen, "RETURN")
    assert labels(screen) == ["Play a test sound", "Disconnect", "Forget it", "Back"] and screen.panel.focus == 0
    press(screen, "RETURN")
    assert noise.tested == ["bluez_output.EE.1"] and screen.panel.title == box.name
    noise.testing = True
    look(screen)
    assert "some music" in screen.panel.lines[0] and not radio.searches, "the search would make gaps in it"
    noise.testing = False
    look(screen)
    assert screen.panel.lines == (devices.LATE,)
    press(screen, "ESCAPE")
    go(screen, "Look for new devices")
    assert radio.asked == [("seek",)] and screen.panel.title == "Bluetooth"
    radio.change(quiet=False)
    run(screen, 0.05)
    assert "Look for new devices" not in labels(screen) and screen.panel.lines == (devices.HOLD, devices.GAPS)


def test_devices_of_somebody_else_have_an_entry_of_their_own(show):
    lamp, star = Device("L1", "Lamp", "", other=True), Device("S1", "Evening Star", "")
    radio = Radio(star, lamp, Device("N1", "Notebook", "computer", other=True))
    screen = show(net=Net(), radio=radio)
    press(screen, "UP", "LEFT", "RETURN")
    assert labels(screen) == [star.name, "Other devices nearby (2)", "How to pair something", "Connect a phone", "Close"] and screen.panel.choices[0].value() == "New"
    press(screen, "DOWN")
    radio.change(devices=(star, lamp))
    run(screen, 0.05)
    assert screen.panel.choices[screen.panel.focus].label == "Other devices nearby (1)", "it stays chosen while the number changes"
    radio.change(devices=(star, lamp, Device("N1", "Notebook", "computer", other=True)))
    run(screen, 0.05)
    go(screen, "Other devices nearby (2)")
    assert labels(screen) == ["Lamp", "Notebook", "Back"] and screen.panel.choices[0].value() == "Unknown" and screen.panel.lines == devices.FOREIGN and look(screen).std() > 5
    press(screen, "ESCAPE")
    assert screen.panel.title == "Bluetooth" and not radio.asked
    go(screen, "Other devices nearby (2)")
    press(screen, "RETURN")
    assert not radio.asked and screen.panel.title == "Other devices nearby", "somebody has pressed twice"
    run(screen, 1.2)
    press(screen, "RETURN")
    assert radio.asked == [("pair", "L1")] and screen.panel.title == "Bluetooth", "where one sees how it goes"


def test_nobody_pairs_what_has_just_slid_under_the_choice(show):
    star, other = Device("S1", "Evening Star", "sound"), Device("X1", "Speaker of a neighbor", "sound")
    radio = Radio(star)
    screen = show(net=Net(), radio=radio)
    press(screen, "UP", "LEFT", "RETURN")
    run(screen, 1.2)
    radio.change(devices=(other, star))
    run(screen, 0.05)
    press(screen, "RETURN")
    assert screen.panel.focus == 0 and not radio.asked
    run(screen, 1.2)
    press(screen, "RETURN")
    assert radio.asked.pop() == ("pair", "X1")
    run(screen, 0.05)
    radio.change(devices=(Device("X2", "Another speaker", "sound"), other, star))
    run(screen, 0.05)
    press(screen, "DOWN", "RETURN")
    assert radio.asked == [("pair", "X1")], "what somebody has gone to by hand counts at once"


def test_a_phone_and_its_code(show):
    radio = Radio()
    screen = show(net=Net(bluetooth="192.168.5.1"), radio=radio)
    screen.settings_panel("Bluetooth")
    assert screen.panel.choices[screen.panel.focus].value() == "Nothing connected"
    press(screen, "RETURN")
    radio.change(visible=120)
    go(screen, "Connect a phone")
    assert radio.asked == [("show", True)] and "choose Pi." in screen.panel.lines[0] and "192.168.5.1" in screen.panel.lines[2]
    radio.change(question="012345")
    run(screen, 0.05)
    assert screen.panel.title == "012 345"
    press(screen, "RETURN")
    assert radio.asked.pop() == ("answer", True)
    radio.change(question="", visible=0, note="Phone is paired.", devices=(Device("DD", "Phone", "phone", paired=True),))
    run(screen, 0.05)
    assert screen.panel.title == "Bluetooth" and screen.panel.lines[0] == "Phone is paired."
    radio.change(typing="123456", busy="Pairing Keyboard K380")
    run(screen, 0.05)
    assert "Type 123456" in screen.panel.lines[0]
    radio.change(typing="", busy="")
    go(screen, "Back")
    assert screen.panel.title == "Settings" and screen.panel.choices[screen.panel.focus].label == "Bluetooth"


def test_the_display_tells_what_a_phone_has_done(show):
    net = Net()
    screen = show(net=net)
    before = look(screen)[30:80, 400:880]
    net.change(busy="Joining Home")
    run(screen, 0.1)
    assert np.abs(look(screen)[30:80, 400:880] - before).max() > 60
    net.change(busy="", note="Connected to Home.", wifi="Home", wifi_address="192.168.1.20", hotspot=False)
    run(screen, 1)
    assert screen.news[0] == "Connected to Home." and screen.news[1] > 5
    screen.news[1] = 0.01
    run(screen, 0.1)
    assert np.abs(look(screen)[30:80, 400:880] - before).max() < 10


def test_the_code_for_a_phone(show):
    from pi_home.seal import Door
    door = Door()
    screen = show(net=Net(), door=door)
    before = look(screen)[20:120, 380:900]
    door.show()
    assert (look(screen)[20:120, 380:900] != before).any()
    screen._phone()
    press(screen, "ESCAPE")
    assert not door.visible and screen.panel is not None, "the first press only hides the code"


def test_what_a_password_can_be():
    assert "8" in wrong_password("1234567") and "letters" in wrong_password("p\u00e4ssword")
    assert not wrong_password("12345678") and not wrong_password("a b:c;d\\e\"'")


# -- what a frame costs -------------------------------------------------------------------------
def test_a_list_of_wifis_is_as_quick_to_draw_as_any_other(wifis):
    """A Raspberry Pi has 16 ms for a frame, and each plate is nine pictures."""
    screen, net = wifis, wifis.net
    net.change(places=tuple(Place(f"Wi-Fi {number}", 90 - number * 9, "password") for number in range(9)))
    run(screen, 0.1)
    screen.frame(1 / 60)
    wifi = screen.pen._used
    screen.pen.finish()
    for choice in screen.panel.choices:
        choice.signal = None
    screen.frame(1 / 60)
    assert wifi - screen.pen._used <= 3 * 7, "three pictures for the bars and the padlock of a Wi-Fi"
    screen.pen.finish()


def test_the_bars_of_a_wifi_have_the_color_of_its_icon(wifis):
    screen, net = wifis, wifis.net
    net.change(places=(Place("A", 90, ""), Place("B", 60, ""), Place("C", 40, "password"), Place("D", 5, "")), known=frozenset())
    seen, rows = look(screen), screen._rows(screen.panel)
    for (_, (x, y, w, _)), color, bars in zip(rows, ((0, 142, 84), (184, 134, 0), (214, 96, 0), (208, 40, 36)), (4, 3, 2, 1), strict=False):
        right, bottom = round(x + w / 2 - 24), round(y) + 9
        assert [near(seen[bottom, right - 27 + bar * 9], color) for bar in range(4)] == [bar < bars for bar in range(4)]
    assert near(seen[round(rows[2][1][1]) + 6, right - 52], (112, 112, 118)) and near(seen[round(rows[0][1][1]) + 6, right - 52], (226, 226, 230)), "a padlock only where there is a password"


def test_what_does_not_change_is_not_asked_for_in_each_frame(show):
    compared, times = [], []

    class Seen(tuple):
        def __ne__(self, other):
            compared.append(1)
            return tuple.__ne__(self, other)

    screen = show(net=Net(), radio=Radio(PAD))
    screen.devices.show()
    screen.known_time = lambda: times.append(1) or (20, 15)
    for _ in range(3):
        screen.radio.change(devices=Seen(screen.radio.now.devices))
        run(screen, 1)
    assert len(compared) <= 6 and 3 <= len(times) <= 4 and screen.clock() == "8:15 PM"


def test_a_tall_panel_does_not_cut_the_icons_in_half(show):
    screen = show(net=Net(), radio=Radio(PAD))
    screen.known_time = lambda: (20, 15)
    screen.connect.quick()
    seen = look(screen)[20:50, 850:1240]
    assert (seen == seen[0, 0]).all(), "they are not drawn"
    screen._power()
    assert look(screen)[20:80, 850:1240].std() > 3, "a small one leaves room for them"


def test_a_finger_starts_an_app(show):
    screen = show()
    run(screen, 0.05, SimpleNamespace(type=pygame.FINGERDOWN, x=screen._tile_x(2) / 1280, y=ROW / 720))
    until = 60
    while screen.result is None and until:
        run(screen, 0.05)
        until -= 1
    assert screen.result == ("start", screen.apps[2])


class Loud:
    """Obeys at once."""

    def __init__(self, settings):
        self.settings, self.note, self.tested, self.testing, self.news, self.line = settings, "", [], False, None, ""
        self.now = sound.Now((sound.Output("a", 1, "jack", "Audio jack"), sound.Output("b", 2, "hdmi", "TV or monitor (HDMI)"), sound.Output("c", 3, "usb", "USB Speakers")), "b")
        self.state, self.there = (60, False), True

    @property
    def chosen(self):
        return next((output for output in self.now.outputs if output.node == self.settings.sound), None)

    def put(self, level):
        self.state = min(100, max(0, level)), False

    def step(self, by):
        self.put(self.state[0] + by)

    def mute(self):
        self.state = self.state[0], not self.state[1]

    def use(self, node):
        self.settings.change(sound=node)
        self.now = replace(self.now, on=node or "b")

    def test(self, node=""):
        self.tested.append(node)

    def near(self):
        return {"EE": "bluez_output.EE.1"}


def test_the_volume_and_where_the_sound_comes_out(show):
    screen = show()
    loud = screen.sound = Loud(screen.settings)
    names = [name for name, _, _ in screen.corner.marks()]
    assert names[-2:] == ["sound", "network"]
    press(screen, "UP", "LEFT")
    x = round(screen.corner.places()[names.index("sound")][1])
    assert screen.corner.mark[1] == "Sound: TV or monitor (HDMI), 60%"
    pictures = [look(screen)[38:78, x - 20:x + 20]]
    for state in (40, False), (0, False), (60, True):
        loud.state = state
        pictures.append(look(screen)[38:78, x - 20:x + 20])
    assert all(np.abs(a - b).max() > 40 for a, b in zip(pictures, pictures[1:], strict=False)), "it shows how loud it is"
    press(screen, "RETURN", "RIGHT", "RIGHT")
    assert screen.panel.title == "Sound" and loud.state == (70, False)
    press(screen, "LEFT", "RETURN")
    assert loud.state == (65, False), "one press too many at the volume leaves the sound on"
    press(screen, "DOWN", "RETURN", "UP")
    assert loud.state == (65, True) and screen.panel.choices[1].value() == "On"
    x, y = 640 - 180 + 430 * 0.3, screen._rows(screen.panel)[0][1][1]
    screen.pads.pointer = x, y
    screen._point(True)
    assert loud.state == (30, False), "a finger on the bar"
    screen.pads.pointer = 300, y
    screen._point(True)
    assert loud.state == (30, False), "and beside it, nothing happens"
    loud.mute()
    press(screen, "RETURN")
    assert loud.state == (30, False), "but it turns the sound on again"
    press(screen, "DOWN", "DOWN", "RETURN")
    assert screen.panel.title == "Play through" and [(choice.label, choice.value() if choice.value else None) for choice in screen.panel.choices[:4]] == [
        ("Automatic (TV)", "Chosen"), ("Audio jack", ""), ("TV or monitor (HDMI)", ""), ("USB Speakers", "")]
    press(screen, "DOWN", "RETURN")
    assert screen.settings.sound == "a" and screen.panel.choices[1].value() == "Chosen" and screen.panel.lines == ("The sound comes out of: Audio jack",)
    loud.now = replace(loud.now, outputs=loud.now.outputs[1:], on="b")
    run(screen, 0.1)
    assert [choice.label for choice in screen.panel.choices[:3]] == ["Automatic (TV)", "TV or monitor (HDMI)", "USB Speakers"] and screen.panel.choices[0].value() == "Chosen", "somebody has unplugged it"
    loud.line = "This display takes no sound. It comes out of: Audio jack"
    run(screen, 0.1)
    assert screen.panel.lines == (loud.line,)
    press(screen, "DOWN", "DOWN", "RETURN", "ESCAPE")
    assert loud.tested == [""] and screen.panel.title == "Sound" and screen.panel.focus == 2
    press(screen, "ESCAPE")
    assert screen.panel is None
    loud.note = "Volume 45%"
    run(screen, 0.1)
    assert screen.news[0] == "Volume 45%" and not loud.note
    screen.settings_panel()
    row = next(choice for choice in screen.panel.choices if choice.label == "Sound")
    assert row.value().startswith("TV or monitor (HDMI), ")
    row.act()
    loud.there = False
    run(screen, 0.1)
    assert screen.panel.title == "Settings" and "Sound" not in [choice.label for choice in screen.panel.choices], "PipeWire has ended"


@pytest.mark.parametrize("deep", [False, True])
def test_the_sound_may_go_while_its_page_from_the_corner_is_open(show, deep):
    """Seen on a Raspberry Pi: PipeWire started again just then, and the whole home screen with it."""
    screen = show()
    loud = screen.sound = Loud(screen.settings)
    press(screen, "UP", "LEFT", "RETURN")
    if deep:
        go(screen, "Play through")
    assert screen.panel.title == ("Play through" if deep else "Sound")
    loud.there = False
    run(screen, 0.1)
    assert screen.panel is None, "it closes, and the home screen stays"


def test_the_panel_says_whose_sound_it_is(show):
    """Somebody with a phone sees two speakers: this one in the picture is for the TV."""
    screen = show()
    screen.sound = Loud(screen.settings)
    screen.hearing.show(lambda: True)
    assert len(screen.panel.lines) == 1
    screen.watch = SimpleNamespace(watching=1)
    screen.hearing.show(lambda: True)
    assert "speaker button of its own" in screen.panel.lines[1]


def test_the_display_says_that_it_takes_no_sound(show):
    screen = show()
    loud = screen.sound = Loud(screen.settings)
    loud.news = "This display takes no sound. It comes out of: Audio jack"
    run(screen, 0.1)
    assert screen.news[0].startswith("This display") and screen.news[1] > 10 and loud.news is None, "once"
    loud.news = ""
    run(screen, 0.1)
    assert screen.news[1] == 0, "another display"


def test_three_presses_lead_to_the_sound(show):
    """For somebody who has never been here: the name of what each icon is about stands below it."""
    screen = show(net=Net(), radio=Radio())
    screen.sound = Loud(screen.settings)
    press(screen, "UP", "LEFT", "LEFT")
    assert screen.corner.mark[1] == "Sound: TV or monitor (HDMI), 60%"
    press(screen, "RETURN")
    assert "Play through" in [choice.label for choice in screen.panel.choices[:3]]


class Hours:
    """A clock of its own, a display with 60 pictures a second, and events that come when they are due."""

    def __init__(self, screen, monkeypatch):
        self.now, self.last, self.due, self.drawn, finish = 100.0, 100.0, [], [], screen.pen.finish
        self.start, self.screen = self.now, screen

        def shown():
            self.drawn.append(self.now)     # when it has been drawn. After that the program waits for the display
            finish()
            self.now = (int(self.now * 60 + 1e-6) + 1) / 60

        monkeypatch.setattr(pygame.display, "flip", lambda: None)       # the real one waits for the real display
        monkeypatch.setattr(screen.pen, "finish", shown)
        monkeypatch.setattr(module, "time", SimpleNamespace(monotonic=lambda: self.now, sleep=self.sleep))
        monkeypatch.setattr(pygame.time, "Clock", lambda: self)
        monkeypatch.setattr(pygame.event, "get", self.get)

    def sleep(self, seconds):
        self.now += max(seconds, 1e-4)

    def tick(self, limit):
        self.now = max(self.now, self.last + 1 / limit)
        gone, self.last = self.now - self.last, self.now
        return gone * 1000

    def get(self):
        news = [event for when, event in self.due if when <= self.now]
        self.due = [(when, event) for when, event in self.due if when > self.now]
        return news

    def run(self, seconds, *events, act=lambda: None):
        """First nothing happens for two seconds. Then ``act``, and events: (after how many seconds, event)."""
        self.screen.result, begin, acts = None, self.now + 2, [act]
        self.due += [(begin + when, event) for when, event in events]

        def until():
            if self.now >= begin and acts:
                acts.pop()()
            if self.now >= begin + seconds:
                self.screen.result = "end", None

        module.run(self.screen, until)
        return begin

    def rate(self, begin, end):
        """Pictures a second between these two moments."""
        return sum(begin <= when < end for when in self.drawn) / (end - begin)


@pytest.fixture()
def resting(show, monkeypatch):
    """A home screen that nobody has touched for a while."""
    hours = Hours(show(), monkeypatch)
    hours.run(1)
    return hours


def test_half_the_pictures_are_enough_when_nothing_moves(resting):
    screen, colors = resting.screen, []
    real = screen.glow
    assert 57 < resting.rate(resting.start, resting.start + 1)
    begin = resting.run(2, act=lambda: setattr(screen, "glow", lambda look: colors.append(real(look)) or colors[-1]))
    assert 28 < resting.rate(begin, begin + 2) < 32 and len(set(map(str, colors))) > 50, "the colors around what is chosen go on"
    steps = [abs(p - q) for old, new in zip(colors, colors[1:], strict=False) for a, b in zip(old, new, strict=True) for p, q in zip(a, b, strict=True)]
    assert max(steps) < 5, "and nobody sees steps in them"


def test_a_controller_that_nobody_has_touched_does_not_steer(show, monkeypatch):
    """Linux has a 0 for a stick until the controller says something. For an Xbox controller at Bluetooth that is all the way to the left and up."""
    screen, axes, far_away = show(), {}, -32768
    pad = SimpleNamespace(get_axis=lambda axis: axes.get(axis, far_away), get_button=lambda button: False, name="Xbox Wireless Controller", quit=lambda: None, as_joystick=lambda: SimpleNamespace(get_instance_id=lambda: 5))
    monkeypatch.setattr("pi_home.pads.controller.Controller", lambda _index: pad)
    screen.at, row = 3, screen.row
    run(screen, 2, SimpleNamespace(type=pygame.CONTROLLERDEVICEADDED, device_index=0))
    assert (screen.at, screen.row) == (3, row), "it lies on the table"
    other = SimpleNamespace(get_axis=lambda axis: 32767 if axis == pygame.CONTROLLER_AXIS_LEFTX else 0, get_button=lambda button: False, name="Another", quit=lambda: None)
    screen.pads.pads[6] = other
    run(screen, 0.1)
    assert screen.at == 4, "and does not disturb the one that somebody holds"
    del screen.pads.pads[6]
    axes.update({pygame.CONTROLLER_AXIS_LEFTX: 300, pygame.CONTROLLER_AXIS_LEFTY: -200})
    run(screen, 0.1)
    axes[pygame.CONTROLLER_AXIS_LEFTX] = far_away
    run(screen, 0.1)
    assert screen.at == 3, "from the first touch on it counts, also all the way to the left"
    run(screen, 0.05, SimpleNamespace(type=pygame.CONTROLLERDEVICEREMOVED, instance_id=5))
    assert not screen.pads.pads and not screen.pads._silent


def test_the_arrow_of_the_system_is_gone_before_there_is_a_window(monkeypatch):
    """With an arrow that moves while the display is off, the graphics driver of the Pi crashes in the kernel."""
    seen = []

    def stop(*_args, **_more):
        seen.append(pygame.mouse.get_visible())
        raise pygame.error("no window here")
    monkeypatch.setattr(pygame.display, "set_mode", stop)
    for _ in range(2):      # after every app the display begins anew, and SDL shows its arrow again
        with pytest.raises(pygame.error):
            open_context(64, 64, hidden=True)
        pygame.display.quit()
    assert seen == [False, False]


def test_the_focus_stays_while_the_home_button_is_held(show):
    """Home and a direction are for the volume, and let a phone in. On the way there, nobody wants to end up on another icon."""
    screen = show()
    down, axes = {pygame.CONTROLLER_BUTTON_GUIDE}, {}
    screen.pads.pads[1] = SimpleNamespace(get_axis=lambda axis: axes.get(axis, 0), get_button=down.__contains__, name="Xbox Wireless Controller", quit=lambda: None)
    right = SimpleNamespace(type=pygame.CONTROLLERBUTTONDOWN, button=pygame.CONTROLLER_BUTTON_DPAD_RIGHT)
    run(screen, 2, right)
    axes[pygame.CONTROLLER_AXIS_LEFTX] = 32767
    run(screen, 1)
    assert screen.at == 0
    axes.clear()
    run(screen, 0.1, SimpleNamespace(type=pygame.KEYDOWN, key=pygame.K_RIGHT, mod=pygame.KMOD_LMETA))
    assert screen.at == 0, "and with a keyboard as well"
    down.clear()
    run(screen, 0.1, right)
    assert screen.at == 1


def test_a_stick_that_trembles_does_not_keep_it_busy(resting):
    kinds = pygame.CONTROLLERAXISMOTION, pygame.JOYAXISMOTION
    begin = resting.run(2, *((number / 200, SimpleNamespace(type=kinds[number % 2], value=(900, 0.03)[number % 2])) for number in range(400)))
    assert 28 < resting.rate(begin, begin + 2) < 32


STICK = SimpleNamespace(get_axis=lambda axis: 32767 if axis == pygame.CONTROLLER_AXIS_LEFTX else 0, get_button=lambda button: False, name="Xbox Wireless Controller", quit=lambda: None)


@pytest.mark.parametrize("what", ["key", "button", "stick", "finger"])
@pytest.mark.parametrize("after", [0.001, 0.009, 0.017, 0.026])
def test_whoever_does_something_is_not_made_to_wait(resting, what, after):
    event = {"key": SimpleNamespace(type=pygame.KEYDOWN, key=pygame.K_RIGHT), "button": SimpleNamespace(type=pygame.CONTROLLERBUTTONDOWN, button=pygame.CONTROLLER_BUTTON_DPAD_RIGHT),
             "stick": SimpleNamespace(type=pygame.CONTROLLERAXISMOTION, value=32767), "finger": SimpleNamespace(type=pygame.FINGERDOWN, x=0.5, y=0.99)}[what]
    if what == "stick":
        real = resting.get
        pygame.event.get = lambda: [resting.screen.pads.pads.update({1: STICK}) or event for event in real()]      # taken back with the fixture
    begin = resting.run(1, (after, event))
    assert 28 <= resting.rate(begin - 0.5, begin) <= 32, "it was at rest"
    first = next(when for when in resting.drawn if when >= begin + after)
    assert first - begin - after <= 1 / 60 + module.NAP + 1e-6, "not longer than with 60 pictures a second"
    assert 57 < resting.rate(first, first + 0.9)
    assert what == "finger" or resting.screen.at > 0


def test_what_a_phone_starts_is_not_made_to_wait(resting):
    screen, asked = resting.screen, []
    begin = resting.run(0.5, act=lambda: asked.append(resting.now) or screen.start(screen.apps[2]))
    assert resting.rate(begin - 0.5, begin) <= 32         # 15 in half a second, or 16 with one at each end
    assert next(when for when in resting.drawn if when >= asked[0]) - asked[0] < 0.005, "the very next picture"
    assert 57 < resting.rate(asked[0], asked[0] + 0.4)


@pytest.mark.parametrize("what", ["news", "bar", "row", "saver"])
def test_all_that_moves_has_all_pictures(resting, what):
    screen, real = resting.screen, resting.screen._draw_hints

    def act():
        if what == "news":
            screen.news = ["Something is new", 0.3, ""]     # it fades
        elif what == "bar":
            screen._draw_hints = lambda look: real(look) or screen.pen.rect(100 + 20 * np.sin(screen.time), 700, 50, 4, (255, 255, 255))
        elif what == "row":
            screen.at = 5
        else:
            screen.settings.change(saver=1)
            screen.pads.idle = 60.0

    begin = resting.run(1, act=act)
    assert resting.rate(begin - 0.5, begin) < 32 and 56 < resting.rate(begin + 0.05, begin + 0.55)


def test_the_screen_saver_has_the_pictures_it_had(resting):
    begin = resting.run(2, act=lambda: resting.screen.settings.change(saver=1) or setattr(resting.screen.pads, "idle", 63.0))
    assert 28 < resting.rate(begin + 0.1, begin + 1.9) < 32


def test_the_green_button_leads_a_phone_to_the_picture_and_lets_it_in(show):
    watch = SimpleNamespace(on=True, port=8082, watching=0, ending=lambda: ":8082/#CODE", phones=())
    screen = show(watch=watch, net=SimpleNamespace(now=network.Now(wifi="Home", wifi_address="192.168.1.20"), look=lambda **_: None))
    screen._phone()
    assert [text for _, text, _ in screen.panel.codes] == ["http://192.168.1.20:8082/#CODE"] and "See this display on the phone" not in [choice.label for choice in screen.panel.choices]
    watch.on = False
    screen._phone()
    assert [text for _, text, _ in screen.panel.codes] == [f"http://192.168.1.20:{network.PORT}"] and "See this display on the phone" in [choice.label for choice in screen.panel.choices]
