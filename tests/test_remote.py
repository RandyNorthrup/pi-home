"""The remote control of a TV, with a stand-in for the kernel."""

import os
import struct
import sys
import types

import pytest

from pi_home import button, remote
from pi_home.button import HomeButton


@pytest.fixture()
def kernel(monkeypatch):
    """Answers like the kernel, and remembers what has been set."""
    state = types.SimpleNamespace(addresses=bytes(remote.ADDRESSES.size), bus=remote.BUS, keys={}, broken=False, buttons=())

    def ioctl(_file, number, data):
        if state.broken:
            raise OSError(25, "not a typewriter")
        if number == remote.GET:
            return state.addresses
        if number == remote.SET:
            state.addresses = data
        elif number == remote.WHICH:
            return struct.pack("HHHH", state.bus, 0, 0, 0)
        elif number == button.WHICH:
            assert len(data) == 0x300 // 8, "as in linux/input-event-codes.h"
            return sum(1 << code for code in state.buttons).to_bytes(len(data), "little")
        elif number == remote.RENAME:
            code, key = struct.unpack("II", data)
            state.keys[code] = key
        return data

    monkeypatch.setitem(sys.modules, "fcntl", types.SimpleNamespace(ioctl=ioctl))
    return state


@pytest.mark.skipif(sys.platform == "win32", reason="the flags of files on Linux")
def test_the_pi_introduces_itself_once(kernel, tmp_path, monkeypatch):
    assert remote.ADDRESSES.size == 92, "as in linux/cec.h"
    monkeypatch.setattr(remote, "PORTS", str(tmp_path / "cec*"))
    assert remote.introduce() == 0
    (tmp_path / "cec0").touch()
    assert remote.introduce() == 1
    _, _, version, number, _, flags, name, *_ = remote.ADDRESSES.unpack(kernel.addresses)
    assert (version, number, flags, name.rstrip(b"\0")) == (5, 1, 2, b"Raspberry Pi")
    before = kernel.addresses = kernel.addresses.replace(b"Raspberry Pi", b"Another name")
    assert remote.introduce() == 1 and kernel.addresses == before
    kernel.broken = True
    assert remote.introduce() == 0


def test_only_the_keys_of_a_tv_get_new_names(kernel):
    assert remote.is_remote(0) and kernel.keys == {0: 28, 13: 1, 9: 172}
    kernel.keys.clear()
    kernel.bus = 3
    assert not remote.is_remote(0) and not kernel.keys
    kernel.broken = True
    assert not remote.is_remote(0)


class Selector:
    """Remembers what somebody listens to."""

    def __init__(self):
        self.paths = {}

    def register(self, file, _events, path):
        self.paths[file] = path

    def unregister(self, file):
        del self.paths[file]


def test_what_has_no_home_button_is_left_alone(kernel, tmp_path, monkeypatch):
    kernel.bus, opened, real = 3, [], os.open
    monkeypatch.setattr(button.os, "open", lambda path, *more: opened.append(os.path.basename(path)) or real(path, *more))
    home, selector = HomeButton(str(tmp_path / "event*")), Selector()

    def listens(name, *buttons, bus=3):
        kernel.buttons, kernel.bus = buttons, bus
        (tmp_path / name).write_bytes(b"")
        home._look(selector)
        return str(tmp_path / name) in selector.paths.values()

    assert listens("event0", 304, 305, 316) and listens("event1", 30, 125) and listens("event2", 172), "a controller, a keyboard, and the keys for media beside it"
    assert not listens("event3"), "the motion sensors of a controller have no buttons at all, but always something to tell"
    assert not listens("event4", 272, 273, 330), "a mouse"
    assert listens("event5", 28, 1, bus=remote.BUS), "the remote control of a TV"
    home._look(selector)
    assert opened == [f"event{number}" for number in range(6)], "each one is asked once"
    (tmp_path / "event3").unlink()
    (tmp_path / "between").write_bytes(b"")     # so that the number of the file is another one
    assert listens("event3", 316), "a controller has come in its place before anybody has looked"
    kernel.broken = True
    assert listens("event6"), "whoever does not tell could have one"
    for file in list(home._devices.values()):
        os.close(file)


@pytest.mark.skipif(sys.platform == "win32", reason="the kernel of Linux tells about buttons")
@pytest.mark.parametrize("tv", [True, False])
def test_back_on_the_remote_leads_home_but_escape_on_a_keyboard_does_not(tmp_path, monkeypatch, tv):
    monkeypatch.setattr(button, "HOLD", 0.2)
    monkeypatch.setattr(button, "LOOK", 0.05)
    monkeypatch.setattr(remote, "is_remote", lambda _file: tv)
    os.mkfifo(tmp_path / "event0")
    home = HomeButton(str(tmp_path / "event*"))
    home.start()
    with open(tmp_path / "event0", "wb", buffering=0) as pipe:
        pipe.write(button.EVENT.pack(0, 0, button.KEY, remote.BACK, 1))
        assert home.pressed.wait(0.8) == tv
        home.close()
