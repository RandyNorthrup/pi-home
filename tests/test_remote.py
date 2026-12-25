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
    state = types.SimpleNamespace(addresses=bytes(remote.ADDRESSES.size), bus=remote.BUS, keys={}, broken=False)

    def ioctl(_file, number, data):
        if state.broken:
            raise OSError(25, "not a typewriter")
        if number == remote.GET:
            return state.addresses
        if number == remote.SET:
            state.addresses = data
        elif number == remote.WHICH:
            return struct.pack("HHHH", state.bus, 0, 0, 0)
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
