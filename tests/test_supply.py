"""Whether the Raspberry Pi gets enough power, and how people hear of it."""

import json
import time
from types import SimpleNamespace
import urllib.request

import pygame
import pytest
from test_screen import look, press, run, show  # noqa: F401  a fixture

from pi_home import apps, supply
from pi_home.main import Home
from pi_home.server import Page
from pi_home.settings import Settings
from pi_home.supply import Draw, Supply, draws


@pytest.fixture()
def alarm(tmp_path, monkeypatch):
    """The file in which the system tells it."""
    place = tmp_path / "hwmon" / "hwmon1"
    place.mkdir(parents=True)
    (place / "name").write_text("rpi_volt\n")
    (place / "in0_lcrit_alarm").write_text("0\n")
    monkeypatch.setattr(supply, "SENSORS", tmp_path / "hwmon")
    return place / "in0_lcrit_alarm"


@pytest.fixture()
def plug(tmp_path, monkeypatch):
    """Put something at the USB."""
    root = tmp_path / "usb"
    root.mkdir()
    monkeypatch.setattr(supply, "DEVICES", root)

    def plug(place, name, most, kind="00", way="80", maker="1234"):
        folder = root / place
        folder.mkdir()
        for file, text in (("product", name), ("bMaxPower", f"{most}mA"), ("bDeviceClass", kind), ("bmAttributes", way), ("idVendor", maker)):
            (folder / file).write_text(text + "\n")
        return folder

    plug("1-1", "Hub", 2, "09", "e0", "0424")       # as they are built into a 3 Model B+
    plug("1-1.1", "Hub", 2, "09", "e0", "0424")
    return plug


def weak(seconds, ago=0.0):
    """A supply that was too weak for so long."""
    found, now = Supply(), time.monotonic()
    found.hear(True, now - ago - seconds)
    found.hear(False, now - ago)
    return found


def test_other_computers_have_no_alarm(tmp_path, monkeypatch):
    monkeypatch.setattr(supply, "SENSORS", tmp_path)
    found = Supply()
    found.start()
    assert not found.there and not found.is_news and not found.low


def test_the_alarm_of_the_system_is_heard(alarm):
    found = Supply()
    alarm.write_text("1\n")
    found.start()
    until = time.monotonic() + 5
    while not found.low and time.monotonic() < until:
        time.sleep(0.02)
    found.stop()
    assert found.there and found.low and found.state() == "Too little power right now."


def test_how_long_it_was_short(alarm):
    found = Supply()
    for now, low in ((100, True), (101, True), (110, False), (200, True), (230, False), (300, True)):
        found.hear(low, now)
    assert found.short(now=310) == 10 + 30 + 10
    assert found.short(since=105, now=310) == 5 + 30 + 10
    assert found.short(since=250, now=310) == 10


def test_a_single_drop_is_not_worth_a_word(alarm):
    assert not weak(3).is_news
    assert weak(8).is_news
    assert not weak(8, ago=supply.RECENT + 60).is_news, "and an hour later it is no news any more"
    assert weak(8, ago=3600).state().startswith("Too little power for 8 seconds, the last time at ")


def test_when_an_app_has_suffered(alarm):
    now = time.monotonic()
    assert weak(8).suffered(now - 60) == pytest.approx(8, abs=0.5)
    assert not weak(8).suffered(now - 3600), "8 seconds in an hour are nothing"
    assert not weak(8, ago=100).suffered(now - 60), "that was before"


def test_what_draws_from_the_raspberry_pi(plug):
    plug("1-1.1.1", "", 2, "ff")
    plug("1-1.2", "Mouse", 98)
    plug("1-1.1.2", "HD Pro  Webcam C920", 500)
    plug("1-1.3", "Microphone", 200)
    assert draws() == [Draw("HD Pro Webcam C920", 500), Draw("Microphone", 200)]


@pytest.mark.parametrize("way, count", [("e0", 0), ("80", 1)])
def test_a_hub_with_its_own_power_supply_feeds_what_hangs_on_it(plug, way, count):
    plug("1-1.2", "Hub", 100, "09", way)
    plug("1-1.2.4", "Webcam", 500)
    assert len(draws()) == count


def test_the_advice_fits_what_is_plugged_in(plug, tmp_path, monkeypatch):
    monkeypatch.setattr(supply, "MODEL", tmp_path / "model")
    assert Supply.tips(draws()) == ["Use a power supply made for it: 5.1 V, 2.5 A or more"]
    (tmp_path / "model").write_text("Raspberry Pi 4 Model B Rev 1.4\0")
    plug("1-1.2", "Webcam", 500)
    assert Supply.tips(draws()) == ["Use a power supply made for it: 5.1 V, 3 A or more", "Still too little? Put it on a USB hub with its own supply"]
    plug("1-1.3", "Recorder", 400)
    assert "Put them on" in Supply.tips(draws())[1]
    said = " ".join(Supply().help())
    assert "up to 900 mA" in said and "Webcam" not in said and "Recorder" not in said


@pytest.mark.parametrize("low", [False, True])
def test_the_test(alarm, monkeypatch, low):
    monkeypatch.setattr(supply, "TRIAL", 0.6)
    monkeypatch.setattr(supply, "cameras", lambda: ["/dev/video99"])
    monkeypatch.setattr(supply, "looking", lambda camera: ["there-is-no-such-program", camera])
    monkeypatch.setattr(supply.os, "cpu_count", lambda: 1)
    found = weak(20)
    assert found.is_news
    found.test()
    assert found.left > 0
    time.sleep(0.2)
    found.hear(low)
    until = time.monotonic() + 10
    while found.testing is not None and time.monotonic() < until:
        time.sleep(0.05)
    assert found.found.startswith("Test: too little" if low else "Test: enough") and not found.left
    assert found.is_news is low, "whoever has plugged in a hub and tests again is rid of the notice"


def test_the_page_tells_it(alarm, plug, install):
    plug("1-1.2", "My secret webcam", 500)
    page = Page(apps.find(), print, 0, "127.0.0.1", supply=weak(20))
    try:
        until = time.monotonic() + 5
        while not page.port and time.monotonic() < until:
            time.sleep(0.02)
        text = urllib.request.urlopen(f"http://127.0.0.1:{page.port}/api/apps", timeout=5).read().decode()
        assert "USB hub" in " ".join(json.loads(text)["supply"]) and "secret" not in text
        page.supply = weak(1)
        assert json.load(urllib.request.urlopen(f"http://127.0.0.1:{page.port}/api/apps", timeout=5))["supply"] == []
        assert b"showWeak" in urllib.request.urlopen(f"http://127.0.0.1:{page.port}/weak.js", timeout=5).read()
    finally:
        page.close()


# -- on the display -----------------------------------------------------------------------------------

def test_the_bolt_is_only_there_when_it_is_needed(show, alarm, plug):  # noqa: F811
    screen = show(supply=weak(1))
    assert "bolt" not in [name for name, _, _ in screen.corner.marks()]
    calm = look(screen)
    screen = show(supply=weak(20))
    assert screen.corner.marks()[0][0] == "bolt"
    x = screen.corner.places()[0][1]
    assert abs(look(screen) - calm)[40:76, int(x) - 160:int(x) + 20].max() > 60, "with a few words beside it"


def test_from_the_bolt_to_what_helps(show, alarm, plug):  # noqa: F811
    plug("1-1.2", "Webcam", 500)
    screen = show(supply=weak(20))
    press(screen, "UP", "LEFT", "LEFT", "LEFT", "LEFT", "LEFT", "LEFT", "RETURN")
    assert screen.panel.title == "Power supply" and screen.panel.paint and screen.panel.high > 100
    look(screen)
    press(screen, "ESCAPE")
    assert screen.panel is None


def test_the_line_below_still_says_how_to_go_back(show, alarm, plug, monkeypatch):  # noqa: F811
    plug("1-1.2", "Webcam", 500)
    plug("1-1.3", "Recorder", 500)
    screen, said = show(supply=weak(20)), []
    screen.settings_panel("Power supply")
    press(screen, "RETURN")
    write = screen.pen.text
    monkeypatch.setattr(screen.pen, "text", lambda text, x, y, *rest, **more: said.append((text, y)) or write(text, x, y, *rest, **more))
    look(screen)
    assert ("OK", 680) in said and ("Back", 680) in said


def test_in_the_settings(show, alarm, plug):  # noqa: F811
    screen = show(supply=weak(0))
    screen.settings_panel("Power supply")
    row = screen.panel.choices[screen.panel.focus]
    assert row.label == "Power supply" and row.value() == "Good"
    press(screen, "RETURN")
    assert screen.panel.lines == ("Enough power.",)
    press(screen, "ESCAPE")
    assert screen.panel.choices[screen.panel.focus].label == "Power supply"
    screen = show()
    screen.settings_panel()
    assert "Power supply" not in [choice.label for choice in screen.panel.choices]


def test_an_app_that_has_suffered_is_told_once(alarm, monkeypatch, tmp_path):
    monkeypatch.setattr("pi_home.main.Supply", lambda: SimpleNamespace(start=lambda: None, suffered=lambda since: 30.0))
    home = Home(Settings(tmp_path / "s.json"), port=0, hidden=True)
    app = SimpleNamespace(id="x", name="Racing", command=["python", "-c", "pass"], environment={}, folder=tmp_path, handover=False)
    assert not home.play(app)
    assert home.weak[:2] == ("Racing", 30.0)
    home.weak, home.told = None, True
    assert not home.play(app)
    assert home.weak is None


def test_what_people_read_after_that(show, alarm, plug):  # noqa: F811
    screen = show(supply=weak(200))
    screen.supplying.tell("Racing", 200, 600)
    said = " ".join(screen.panel.lines)
    assert said == "Racing was slower than it can be. For 3 minutes of 10 minutes the Raspberry Pi did not get enough power."
    look(screen)
    press(screen, "RETURN")
    assert screen.panel.title == "Power supply"
    run(screen, 0.1)
    press(screen, "ESCAPE")
    assert screen.panel is None
    assert pygame.display.get_init()
