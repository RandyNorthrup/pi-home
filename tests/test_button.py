"""The home button, with a pipe in the place of a controller."""

import os
import sys
import time

import pytest

from pi_home import button
from pi_home.button import ASIDE, AXIS, EVENT, HAT, KEY, RIGHT, HomeButton

pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="the kernel of Linux tells about buttons")


@pytest.fixture()
def pad(tmp_path, monkeypatch):
    monkeypatch.setattr(button, "HOLD", 0.3)
    monkeypatch.setattr(button, "LOOK", 0.05)
    home = HomeButton(str(tmp_path / "event*"))
    home.start()
    os.mkfifo(tmp_path / "event0")
    with open(tmp_path / "event0", "wb", buffering=0) as pipe:
        yield home, lambda *events: pipe.write(b"".join(EVENT.pack(0, 0, *event) for event in events))
        home.close()


def test_it_has_to_be_held(pad):
    home, send = pad
    send((KEY, 316, 1))
    time.sleep(0.1)
    send((KEY, 316, 0))
    assert not home.pressed.wait(0.6), "a short press belongs to the app"
    send((KEY, 304, 1), (0, 0, 0))
    assert not home.pressed.wait(0.6), "another button"
    send((KEY, 316, 1), (0, 0, 0))
    assert home.pressed.wait(2)
    home.pressed.clear()
    assert not home.pressed.wait(0.6), "once is enough"


def test_a_controller_that_is_unplugged_while_the_button_is_held(tmp_path, monkeypatch):
    monkeypatch.setattr(button, "LOOK", 0.05)
    monkeypatch.setattr(button, "HOLD", 0.5)
    os.mkfifo(tmp_path / "event0")
    home = HomeButton(str(tmp_path / "event*"))
    home.start()
    with open(tmp_path / "event0", "wb", buffering=0) as pipe:
        pipe.write(EVENT.pack(0, 0, KEY, 316, 1))
        time.sleep(0.2)
    (tmp_path / "event0").unlink()
    assert not home.pressed.wait(1) and home.is_alive()
    home.close()


def test_the_volume(pad):
    home, send = pad
    heard = []
    home.volume = heard.append
    send((KEY, 115, 1), (KEY, 115, 2), (KEY, 115, 0), (KEY, 114, 1), (KEY, 113, 1), (KEY, 113, 2), (AXIS, HAT, -1), (AXIS, HAT, 0), (KEY, 544, 1))
    time.sleep(0.2)
    assert heard == [5, 5, -5, 0], "the cross alone belongs to the app"
    send((KEY, 316, 1), (AXIS, HAT, -1), (AXIS, HAT, 0), (AXIS, HAT, 1), (KEY, 544, 1), (KEY, 545, 1))
    assert not home.pressed.wait(0.6) and heard[4:] == [10, -10, 10, -10], "held for the volume, and not to come home"
    send((KEY, 316, 0), (KEY, 316, 1))
    assert home.pressed.wait(2)


@pytest.fixture()
def yes(pad, monkeypatch):
    """``yes(events)``: how often somebody has said yes a moment after them."""
    home, send = pad
    said = []
    home.agree = lambda: said.append(1)
    monkeypatch.setattr(button, "AGREE", 0.4)
    monkeypatch.setattr(button, "is_real", lambda path: home.is_here)
    home.is_here = True

    def after(*events, seconds=0.7):
        send(*events)
        time.sleep(seconds)
        return len(said)
    return home, after


def test_the_home_button_and_right_together_say_yes(yes):
    home, after = yes
    assert after((KEY, 316, 1), (AXIS, ASIDE, 1)) == 1 and not home.pressed.is_set(), "and that does not lead home"
    assert after((KEY, 316, 0), (AXIS, ASIDE, 0)) == 1, "once"
    assert after((KEY, 316, 1), (KEY, RIGHT, 1)) == 2, "some controllers have a button for right"


def test_a_yes_has_to_be_meant(yes):
    home, after = yes
    assert after((AXIS, ASIDE, 1)) == 0, "right alone"
    assert after((AXIS, ASIDE, 0), (KEY, 316, 1), (AXIS, ASIDE, -1)) == 0, "left"
    assert after((AXIS, ASIDE, 0), (KEY, 316, 0), (KEY, 316, 1), (AXIS, ASIDE, 1), seconds=0.2) == 0 and after((AXIS, ASIDE, 0)) == 0, "too short"
    assert after((KEY, 316, 0), (KEY, 316, 1), (AXIS, ASIDE, 1), seconds=0.2) == 0 and after((KEY, 316, 0)) == 0, "let go of the home button too early"
    assert after((AXIS, ASIDE, 0), (KEY, 125, 1), (AXIS, ASIDE, 1)) == 0, "the Windows key is no home button of a controller"
    home.is_here = False
    assert after((KEY, 125, 0), (AXIS, ASIDE, 0), (KEY, 316, 1), (AXIS, ASIDE, 1)) == 0, "the controller of a phone, or of another program"


def test_what_a_program_has_made_is_nothing_in_a_hand(tmp_path, monkeypatch):
    monkeypatch.setattr(button, "DEVICES", tmp_path / "class")
    (tmp_path / "class").mkdir()
    for name, place in ("event1", "devices/virtual/input/input9/event1"), ("event2", "devices/virtual/misc/uhid/0005/input/input3/event2"), ("event3", "devices/platform/usb1/input/input4/event3"):
        (tmp_path / place).mkdir(parents=True)
        (tmp_path / "class" / name).symlink_to(tmp_path / place)
    assert [button.is_real(f"/dev/input/event{number}") for number in (1, 2, 3, 4)] == [False, True, True, False], "Bluetooth is real as well, and what is gone is nothing"
