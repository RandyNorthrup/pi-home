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
    pad = hands.Hands()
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
    pad = hands.Hands()
    pad.hold(["rt"])
    setup = next(data for what, data in linux.asked if what == hands._SETUP)
    assert struct.unpack("4H80sI", setup)[1:3] == (0x045E, 0x028E)
    assert (3, 5, 255) in linux.pressed
    pad.close()


def test_a_page_that_is_gone_holds_nothing(linux, monkeypatch):
    monkeypatch.setattr(hands, "LETS_GO", 0.1)
    monkeypatch.setattr(hands, "STAYS", 0.6)
    pad = hands.Hands()
    pad.hold(["right", "nonsense"])
    time.sleep(0.45)
    assert linux.pressed[-2:] == [(3, 0x10, 0), (0, 0, 0)]
    time.sleep(0.6)
    assert linux.closed == 1, "and after a while the controller goes"
    assert pad.hold(["a"]) and linux.closed == 1, "it comes back when it is needed"
    pad.close()


def test_without_the_right_to_it_there_is_no_controller(linux):
    linux.broken = True
    pad = hands.Hands()
    assert not pad.there and not pad.hold(["a"])
