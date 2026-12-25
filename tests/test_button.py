"""The home button, with a pipe in the place of a controller."""

import os
import sys
import time

import pytest

from pi_home import button
from pi_home.button import EVENT, KEY, HomeButton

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
