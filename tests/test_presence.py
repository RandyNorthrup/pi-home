"""What is plugged in, as Linux tells it."""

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
