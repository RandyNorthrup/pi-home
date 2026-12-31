"""A controller that nobody has touched yet holds no direction. The numbers are those of real controllers."""

import importlib.util
from pathlib import Path
import struct
import sys
from types import SimpleNamespace

import pytest

SCRIPTS = Path(__file__).resolve().parent.parent / "scripts"
X, Y, Z, RX, RY, RZ, GAS, BRAKE = 0, 1, 2, 3, 4, 5, 9, 10


@pytest.fixture()
def rest(monkeypatch):
    if sys.platform == "win32":
        monkeypatch.setitem(sys.modules, "fcntl", SimpleNamespace(ioctl=None))
        monkeypatch.setattr("os.O_NONBLOCK", 0, raising=False)
        monkeypatch.setattr("os.O_CLOEXEC", 0, raising=False)
    spec = importlib.util.spec_from_file_location("rest", SCRIPTS / "rest.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def axes(low, high, *which, value=0):
    return {axis: (value, low, high, 0, 0, 0) for axis in which}


XBOX_BLUETOOTH = axes(0, 65535, X, Y, Z, RZ) | axes(0, 1023, GAS, BRAKE)
XBOX_CABLE = axes(-32768, 32767, X, Y, RX, RY) | axes(0, 1023, Z, RZ)


@pytest.mark.parametrize("found, wanted", [
    (XBOX_BLUETOOTH, dict.fromkeys((X, Y, Z, RZ), 32768)),
    (XBOX_CABLE, {}),
    (axes(0, 255, X, Y, Z, RZ), dict.fromkeys((X, Y, Z, RZ), 128)),
    (axes(0, 255, X, Y, Z, RX, RY, RZ), {X: 128, Y: 128}),      # a PlayStation 4: two of the others are triggers, and Linux does not say which
    (axes(0, 255, X, Y), {X: 128, Y: 128}),
    (axes(0, 1, X, Y), {}),
    (axes(0, 255, X), {}),
    ({}, {}),
], ids=["Xbox at Bluetooth", "Xbox at a cable", "simple", "PlayStation", "one stick", "two switches", "a wheel", "nothing"])
def test_sticks_that_have_said_nothing_are_in_the_middle(rest, found, wanted):
    assert rest.rested(found) == wanted


def test_a_controller_that_somebody_uses_is_left_alone(rest):
    held = XBOX_BLUETOOTH | {X: (0, 0, 65535, 0, 0, 0), Y: (31000, 0, 65535, 0, 0, 0)}
    assert rest.rested(held) == {}, "all the way to the left is where somebody holds it"


class Linux:
    """Devices by their name: (keys, axes). It answers like the kernel."""

    def __init__(self, devices):
        self.devices, self.open_ones, self.written = devices, {}, []

    def open(self, place, flags):
        if place not in self.devices:
            raise OSError(2, "gone")
        self.open_ones[len(self.open_ones) + 100] = place
        return 99 + len(self.open_ones)

    def ioctl(self, line, request, data):
        keys, facts = self.devices[self.open_ones[line]]
        number, size = request & 0xFF, request >> 16 & 0x3FFF
        assert size == len(data) and request >> 8 & 0xFF == ord("E")
        if number == 0x21:
            return sum(1 << key for key in keys).to_bytes(size, "little")
        if number >= 0xC0:
            facts[number - 0xC0] = struct.unpack("6i", data)
            self.written.append(self.open_ones[line])
            return data
        return struct.pack("6i", *facts.get(number - 0x40, (0,) * 6))


def test_only_controllers_are_changed_and_only_their_value(rest, monkeypatch):
    pad, touch, cable = dict(XBOX_BLUETOOTH), axes(0, 4095, X, Y), dict(XBOX_CABLE)
    pad[X] = (0, 0, 65535, 255, 4095, 7)
    linux, closed = Linux({"pad": ({0x130, 0x131}, pad), "touch": ({0x14A}, touch), "cable": ({0x130}, cable)}), []
    monkeypatch.setattr(rest, "os", SimpleNamespace(open=linux.open, close=closed.append, O_RDONLY=0, O_NONBLOCK=0, O_CLOEXEC=0))
    monkeypatch.setattr(rest, "fcntl", linux)
    rest.main(["gone", "touch", "cable", "pad"])
    assert pad[X] == (32768, 0, 65535, 255, 4095, 7) and pad[RZ][0] == 32768 and pad[GAS][0] == 0, "a trigger does rest at 0"
    assert set(linux.written) == {"pad"} and len(closed) == 3
    assert touch == axes(0, 4095, X, Y), "the corner of a touch screen is not the middle"


def test_the_installer_puts_it_where_only_root_can_change_it():
    text, installer = (SCRIPTS / "pads.sh").read_text(encoding="utf-8"), (SCRIPTS / "install.sh").read_text(encoding="utf-8")
    assert "PROGRAM=/usr/local/lib/pi-home/rest.py" in text and "-o root -g root \"$FOLDER/rest.py\" \"$PROGRAM\"" in text
    assert installer.count("  \"$FOLDER/scripts/pads.sh\" --remove") == 1 == installer.count("\n\"$FOLDER/scripts/pads.sh\" ||") and installer.index("pads.sh\" --remove") < installer.index("rmdir \"$(dirname \"$HELPER\")\"")
