"""What is plugged in, as Linux tells it."""

import struct
import sys
from types import SimpleNamespace

import pytest

from pi_home import presence

CLONE = """I: Bus=0003 Vendor=045e Product=028e Version=0110
N: Name="Phone 1"
S: Sysfs=/devices/virtual/input/input9
H: Handlers=event5 js0
"""
XBOX = """I: Bus=0005 Vendor=045e Product=0b13 Version=0509
N: Name="Xbox Wireless Controller"
S: Sysfs=/devices/virtual/misc/uhid/0005:045E:0B13.0003/input/input12
H: Handlers=kbd event6 js1
"""
KEYS = """N: Name="Keyboard K380"
S: Sysfs=/devices/platform/soc/usb1/input/input3
H: Handlers=sysrq kbd leds event2
"""


@pytest.mark.parametrize("devices, count", [((), 0), ((KEYS, CLONE), 0), ((KEYS, XBOX), 1), ((CLONE, XBOX, XBOX), 2)])
def test_real_controllers_count_and_those_of_phones_do_not(tmp_path, monkeypatch, devices, count):
    monkeypatch.setattr(presence, "INPUTS", tmp_path / "devices")
    (tmp_path / "devices").write_text("\n".join(devices), encoding="utf-8")
    assert presence.controllers() == count


@pytest.mark.parametrize("status, edid, there", [("connected", b"\0\xff", True), ("connected", b"", False), ("disconnected", b"\0\xff", False)])
def test_only_a_real_display_tells_who_made_it(tmp_path, monkeypatch, status, edid, there):
    monkeypatch.setattr(presence, "SCREENS", tmp_path)
    (tmp_path / "version").write_text("drm")
    assert presence.display(), "nobody can tell"
    for name, state, maker in ("card0-Writeback-1", "unknown", b""), ("card0-HDMI-A-1", status, edid):
        (tmp_path / name).mkdir()
        (tmp_path / name / "status").write_text(f"{state}\n")
        (tmp_path / name / "edid").write_bytes(maker)
    assert presence.display() is there


def test_a_display_at_the_ribbon_cable_tells_nothing_but_is_there(tmp_path, monkeypatch):
    monkeypatch.setattr(presence, "SCREENS", tmp_path)
    (tmp_path / "card0-DSI-1").mkdir()
    (tmp_path / "card0-DSI-1" / "status").write_text("connected\n")
    (tmp_path / "card0-DSI-1" / "edid").write_bytes(b"")
    assert presence.display()


@pytest.mark.parametrize("awake, there, new", [(30, False, True), (899, False, True), (901, False, False), (30, True, False)])
def test_only_a_raspberry_pi_without_a_display_that_has_just_got_power_is_new(monkeypatch, awake, there, new):
    monkeypatch.setattr(presence, "awake", lambda: awake)
    monkeypatch.setattr(presence, "display", lambda: there)
    assert presence.is_new() is new


CABLE = """I: Bus=001e Vendor=0000 Product=0000 Version=0001
N: Name="vc4-hdmi-0"
S: Sysfs=/devices/platform/soc/hdmi/rc/rc0/input0
H: Handlers=kbd event0
B: KEY=ffffc000000000 3ff 0 400000320fc200 40830c900000000 0 210300 49d2c040ec00 1e378000000000 8010000010000000
"""
LETTERED = """I: Bus=0003 Vendor=046d Product=c31c Version=0110
N: Name="Logitech USB Keyboard"
S: Sysfs=/devices/platform/soc/usb1/input/input3
H: Handlers=sysrq kbd leds event2
B: KEY=1000000000007 ff9f207ac14057ff febeffdfffefffff fffffffffffffffe
"""
HEADSET = """I: Bus=0003 Vendor=0d8c Product=0014 Version=0100
N: Name="C-Media USB Audio Device"
S: Sysfs=/devices/platform/soc/usb1/input/input4
H: Handlers=kbd event3
B: KEY=e000000000000 0
"""
MOUSE = """I: Bus=0003 Vendor=046d Product=c077 Version=0111
N: Name="Logitech USB Optical Mouse"
S: Sysfs=/devices/platform/soc/usb1/input/input5
H: Handlers=mouse0 event4
B: KEY=ff0000 0 0 0 0
"""
PADDLE = """I: Bus=0005 Vendor=054c Product=0ce6 Version=8100
N: Name="DualSense Wireless Controller Touchpad"
S: Sysfs=/devices/virtual/misc/uhid/0005/input/input14
H: Handlers=mouse1 event8
B: PROP=5
B: KEY=2420 10000 0 0 0 0
"""
GLASS = """I: Bus=0003 Vendor=0eef Product=0005 Version=0110
N: Name="Waveshare Touch"
S: Sysfs=/devices/platform/soc/usb1/input/input6
H: Handlers=mouse2 event5
B: PROP=2
B: KEY=400 0 0 0 0 0
"""


@pytest.mark.parametrize("device, kind", [(XBOX, "controller"), (CLONE, None), (LETTERED, "keyboard"), (CABLE, None), (HEADSET, None), (MOUSE, "mouse"), (PADDLE, None), (GLASS, "touch"), (LETTERED.replace("/platform/soc/usb1", "/virtual"), None)])
def test_what_somebody_has_in_the_hands(tmp_path, monkeypatch, device, kind):
    monkeypatch.setattr(presence, "INPUTS", tmp_path / "devices")
    monkeypatch.setattr(presence, "WORD", 64)
    (tmp_path / "devices").write_text(device, encoding="utf-8")
    assert presence.inputs() == ((kind,) if kind else ())


@pytest.fixture
def cable(tmp_path, monkeypatch):
    """A line to a TV. What is written to ``edid`` is what the TV says about itself."""
    (tmp_path / "card0-HDMI-A-1").mkdir()
    for name, words in ("status", b"connected"), ("edid", b""), ("connector_id", b"35"):
        (tmp_path / "card0-HDMI-A-1" / name).write_bytes(words)
    monkeypatch.setattr(presence, "SCREENS", tmp_path)
    return tmp_path / "card0-HDMI-A-1" / "edid"


def test_a_tv_that_comes_later_is_noticed_and_then_left_alone(cable):
    now, looks = SimpleNamespace(time=0.0), []

    def look():
        looks.append(now.time)
        if now.time >= 20:
            cable.write_bytes(b"\0\xff")
    plug = presence.Plug(look, clock=lambda: now.time)
    while now.time < 60:
        plug.look()
        plug.rest()
        now.time += 0.5
    assert looks == [0, 10, 20], "not in every picture, and not any more as soon as the TV has said something"
    assert presence.display()


def test_no_right_to_look_is_no_reason_to_stop(cable):
    def look():
        raise PermissionError("not yours")
    plug = presence.Plug(look, clock=lambda: 0.0)
    plug.look()
    plug.rest()
    assert cable.read_bytes() == b""


@pytest.mark.skipif(sys.platform != "linux", reason="needs the numbers of Linux")
def test_linux_is_asked_for_a_fresh_look_at_the_right_line(cable, tmp_path, monkeypatch):
    import fcntl
    asked, lines = [], tmp_path / "fd"
    lines.mkdir()
    for number, place in (3, "/dev/dri/card0"), (4, "/dev/dri/renderD128"), (5, "/dev/null"):
        (lines / str(number)).symlink_to(place)
    monkeypatch.setattr(presence, "OPEN", lines)
    monkeypatch.setattr(fcntl, "ioctl", lambda line, what, words: asked.append((line, what, struct.unpack("4Q12I", words))))
    presence.look_again()
    assert asked == [(3, 0xC05064A7, (0, 0, 0, 0, 0, 0, 0, 0, 35, 0, 0, 0, 0, 0, 0, 0))]
