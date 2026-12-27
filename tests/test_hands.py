"""The controller that a page presses, with a stand-in for Linux."""

import struct
import time
from types import SimpleNamespace

import pytest

from pi_home import hands


@pytest.fixture()
def linux(monkeypatch):
    """What Linux has been told: the wishes, and the buttons as (kind, number, value)."""
    told = SimpleNamespace(asked=[], pressed=[], closed=0, broken=False)

    def write(device, data):
        for at in range(0, len(data), hands._EVENT.size):
            _, _, *event = hands._EVENT.unpack(data[at:at + hands._EVENT.size])
            told.pressed.append(tuple(event))

    def start(path, flags):
        if told.broken:
            raise PermissionError(path)
        return 7

    def close(device):
        told.closed += 1

    monkeypatch.setattr(hands, "os", SimpleNamespace(open=start, write=write, close=close, access=lambda *_: not told.broken, O_WRONLY=0, O_NONBLOCK=0, O_CLOEXEC=0, W_OK=2))
    monkeypatch.setattr(hands, "ioctl", lambda device, what, data=0: told.asked.append((what, data)))
    return told


def test_a_button_goes_down_and_up(linux):
    pad = hands.Pad("x", "Phone 1")
    assert pad.hold([]) and not linux.pressed, "it is there before somebody presses the first button"
    pad.hold(["a"])
    pad.hold(["a", "left"])
    pad.hold(["left"])
    pad.hold([])
    assert [event for event in linux.pressed if event[0]] == [(1, 0x130, 1), (3, 0x10, -1), (1, 0x130, 0), (3, 0x10, 0)]
    assert linux.pressed.count((0, 0, 0)) == 4, "and each time Linux hears that this was all"
    pad.close()
    assert linux.closed == 1


def test_it_is_a_controller_that_games_know(linux):
    pad = hands.Pad("x", "Phone 1")
    pad.hold(["rt"], {"left": [1, -0.5]})
    setup = next(data for what, data in linux.asked if what == hands._SETUP)
    assert struct.unpack("4H80sI", setup)[1:3] == (0x045E, 0x028E)
    assert {(3, 5, 255), (3, 0, 32767), (3, 1, -16384)} <= set(linux.pressed)
    pad.hold(["rt"])
    assert {(3, 0, 0), (3, 1, 0)} <= set(linux.pressed), "a stick that nobody holds is in the middle"
    pad.close()


def test_a_page_that_is_gone_holds_nothing(linux, monkeypatch):
    monkeypatch.setattr(hands, "LETS_GO", 0.1)
    monkeypatch.setattr(hands, "STAYS", 0.6)
    pad = hands.Pad("x", "Phone 1")
    pad.hold(["right", "nonsense"], {"right": [0, 1]})
    time.sleep(0.45)
    assert set(linux.pressed[-3:]) == {(3, 0x10, 0), (3, 4, 0), (0, 0, 0)}
    time.sleep(0.6)
    assert linux.closed == 1, "and after a while the controller goes"
    assert pad.hold(["a"]) and linux.closed == 1, "it comes back when it is needed"
    pad.close()


def test_without_the_right_to_it_there_is_no_controller(linux):
    linux.broken = True
    pad = hands.Hands()
    assert not pad.there and not pad.hold("one", ["a"])


def test_each_phone_has_a_controller_of_its_own(linux):
    pads = hands.Hands()
    assert all(pads.hold(who, []) for who in "abcd") and pads.hold("a", ["x"])
    names = [struct.unpack("4H80sI", data)[4].rstrip(b"\0") for what, data in linux.asked if what == hands._SETUP]
    assert names == [b"Phone 1", b"Phone 2", b"Phone 3", b"Phone 4"]
    assert not pads.hold("e", ["a"]), "more do not fit"
    pads._pads["b"].close()
    linux.asked.clear()
    assert pads.hold("e", ["a"])
    assert next(data for what, data in linux.asked if what == hands._SETUP)[8:15] == b"Phone 2", "until one of them has gone"
    pads.close()
    assert linux.closed == 5


def test_fingers_on_the_picture_are_a_touch_screen(linux):
    glass = hands.Hands()
    wide = hands.Glass.WIDE
    glass.touch("one", {"5": (0, 1)})
    assert (hands._KIND, 1) in linux.asked, "or it would be a touchpad that moves a pointer"
    assert linux.pressed == [(3, 0x2F, 0), (3, 0x39, 1), (3, 0x35, 0), (3, 0x36, wide), (3, 0, 0), (3, 1, wide), (1, 0x14A, 1), (0, 0, 0)]
    linux.pressed.clear()
    glass.touch("two", {"5": (1, 0)})
    assert linux.pressed[:2] == [(3, 0x2F, 1), (3, 0x39, 2)] and (1, 0x14A, 1) not in linux.pressed, "the finger of somebody else is one more"
    linux.pressed.clear()
    glass.touch("one", {"5": (0.5, 1)})
    assert linux.pressed == [(3, 0x2F, 0), (3, 0x35, round(wide / 2)), (3, 0x36, wide), (3, 0, round(wide / 2)), (3, 1, wide), (0, 0, 0)]
    linux.pressed.clear()
    glass.touch("one", {})
    glass.touch("two", {})
    assert linux.pressed[:2] == [(3, 0x2F, 0), (3, 0x39, -1)] and linux.pressed[-2:] == [(1, 0x14A, 0), (0, 0, 0)]
    glass.close()
    assert linux.closed == 1


def test_a_phone_that_is_gone_leaves_no_finger_behind(linux, monkeypatch):
    monkeypatch.setattr(hands, "LETS_GO", 0.1)
    glass = hands.Glass("x")
    for phone in range(4):
        glass.lay(phone, {str(number): (0.1 * number, 0) for number in range(hands.FINGERS)})
        time.sleep(0.45)
        assert linux.pressed[-2:] == [(1, 0x14A, 0), (0, 0, 0)], "it lets go"
    glass.lay("next", {"1": (0, 0)})
    assert (3, 0x2F, 0) in linux.pressed[-8:], "and there is room for others"
    glass.close()
