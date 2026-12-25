"""The home screen itself, drawn into a hidden window."""

from types import SimpleNamespace

import numpy as np
from PIL import Image
import pygame
import pytest

from pi_home import apps, network
from pi_home.gl import GLError
from pi_home.screen import EDGE, GAP, ROW, REST, SIDE, Screen
from pi_home.settings import Settings


@pytest.fixture()
def show(install):
    import os
    for number, color in enumerate(((250, 0, 0), (0, 250, 0), (0, 0, 250), (250, 250, 0), (250, 0, 250), (0, 250, 250))):
        Image.new("RGB", (64, 64), color).save(install(f"App {number}", cover="c.png", about="Something") / "c.png")
    shown = []

    def show(found=None, **options):
        try:
            screen = Screen(apps.find() if found is None else found, Settings(), hidden=True, **options)
        except (pygame.error, GLError, OSError) as error:
            if os.environ.get("PI_HOME_NEEDS_GL"):
                raise
            pytest.skip(f"no OpenGL ES 2: {error}")
        shown.append(screen)
        run(screen, 0.5)
        return screen

    yield show
    for screen in shown:
        screen.close()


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
    pad = SimpleNamespace(name="Xbox Wireless Controller", axes={}, as_joystick=lambda: SimpleNamespace(get_instance_id=lambda: 3))
    pad.get_axis = lambda axis: pad.axes.get(axis, 700)
    monkeypatch.setattr("pi_home.pads.controller.Controller", lambda _index: pad)
    run(screen, 0.05, SimpleNamespace(type=pygame.CONTROLLERDEVICEADDED, device_index=0))
    assert screen.pads.names == ("A", "B", "Xbox button")
    run(screen, 0.05, SimpleNamespace(type=pygame.CONTROLLERBUTTONDOWN, button=pygame.CONTROLLER_BUTTON_DPAD_RIGHT))
    assert screen.at == 1
    run(screen, 0.75)
    assert screen.at >= 3, "holding it repeats"
    run(screen, 0.05, SimpleNamespace(type=pygame.CONTROLLERBUTTONUP, button=pygame.CONTROLLER_BUTTON_DPAD_RIGHT))
    at = screen.at
    pad.axes[pygame.CONTROLLER_AXIS_LEFTX] = -30000
    run(screen, 0.1)
    assert screen.at == at - 1
    pad.axes.clear()
    pad.name = "DualSense Wireless Controller"
    run(screen, 0.1)
    assert screen.pads.names[2] == "PS button" and screen.at == at - 1
    run(screen, 0.05, SimpleNamespace(type=pygame.CONTROLLERDEVICEREMOVED, instance_id=3))
    assert screen.pads.names[0] == "Enter"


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


def test_the_mouse(show):
    screen = show()

    def point(x, y, click=0):
        events = [SimpleNamespace(type=pygame.MOUSEMOTION, pos=(x, y))]
        run(screen, 0.05, *events, *([SimpleNamespace(type=pygame.MOUSEBUTTONDOWN, pos=(x, y), button=click)] if click else []))

    point(round(screen._tile_x(2)), ROW)
    assert screen.at == 2 and screen.leaving is None
    point(round(screen._round_x(2)), 548, 1)
    assert screen.panel.title == "Power"
    x, y, _, _ = screen._rows(screen.panel)[2]
    point(round(x), round(y), 1)
    assert screen.panel is None and screen.result is None
    point(round(screen._tile_x(1)), ROW, 1)
    assert screen.leaving[0].name == "App 1"


def test_a_message_and_the_app_that_was_on(show):
    screen = show(focus="app-3", message="App 3 has stopped because of an error.")
    assert screen.at == 3 and screen.panel.lines
    press(screen, "RETURN")
    assert screen.panel is None


def test_nothing_is_installed(show):
    screen = show([])
    press(screen, "UP", "LEFT", "RETURN", "ESCAPE")
    assert screen.leaving is None and screen.row == 1 and look(screen).std() > 5


def test_the_screen_saver_moves_is_dark_and_the_first_press_only_ends_it(show):
    screen = show()
    screen.known_time = lambda: (0, 5)
    assert screen.settings.saver == 3 and look(screen).mean() > 150
    bright = np.zeros((720, 1280), int)
    for minute in range(20):
        screen.pads.idle = 3 * 60 + 10 + minute * 53
        seen = look(screen)
        assert 1 < seen.mean() < 45 and seen.max() < 190, "a little light, and never much"
        bright += seen.max(2) > 40
    assert bright.max() <= 13, "no place stays bright"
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
    without = look(screen)[40:76, 1100:1240]
    screen.known_time = lambda: (0, 5)
    with_ = look(screen)[40:76, 1100:1240]
    assert without.std() < 1 < with_.std()
