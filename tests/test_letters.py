"""Which keys write what somebody has typed on a phone."""

import ctypes.util
import sys
import time

import pytest

from pi_home import hands, letters
from tests.test_hands import linux

__all__ = ["linux"]


@pytest.fixture(autouse=True)
def american(monkeypatch):
    monkeypatch.setattr(letters, "_ask", lambda words: {})
    letters.table.cache_clear()
    yield
    letters.table.cache_clear()


def test_a_text_becomes_keys():
    assert letters.strokes("aB1!\n") == [(30,), (42, 48), (2,), (42, 2), (28,)]
    assert letters.strokes("\b ") == [(14,), (57,)]
    assert letters.strokes("\u201cit\u2019s\u201d") == letters.strokes("\"it's\""), "phones make such signs by themselves"
    assert letters.strokes("a\u00e9b") == letters.strokes("ab") and letters.lost("a\u00e9b\u00e9 \n") == "\u00e9"
    assert len(letters.strokes("a" * 999)) == letters.MOST


def test_what_a_browser_calls_the_keys():
    assert letters.held(["Shift", "A", "ArrowUp", "Nonsense"]) == {42, 30, 103}


def test_a_keyboard_of_another_country(tmp_path, monkeypatch):
    file = tmp_path / "keyboard"
    file.write_text('# a comment\nXKBMODEL="pc105"\nXKBLAYOUT="de"\nXKBVARIANT=""\nBACKSPACE="guess"\n')
    assert letters.country(file) == {"MODEL": "pc105", "LAYOUT": "de"}
    monkeypatch.setattr(letters, "FILE", file)
    assert letters.environment() == {"XKB_DEFAULT_MODEL": "pc105", "XKB_DEFAULT_LAYOUT": "de"}
    monkeypatch.setattr(letters, "FILE", tmp_path / "none")
    assert letters.environment() == {}


@pytest.mark.skipif(not ctypes.util.find_library("xkbcommon"), reason="there is no libxkbcommon")
def test_the_real_table_of_another_country(monkeypatch):
    monkeypatch.undo()
    german = letters._ask({"MODEL": "pc105", "LAYOUT": "de"})
    assert german["z"] == (21,) and german["y"] == (44,) and german["@"] == (100, 16) and german["?"] == (42, 12)


def test_a_new_keyboard_waits_until_everybody_knows_it(linux, monkeypatch):
    monkeypatch.setattr(hands, "READY", 0.3)
    write, heard = hands.os.write, []
    monkeypatch.setattr(hands.os, "write", lambda device, data: heard.append(time.monotonic()) or write(device, data))
    keyboard, begun = hands.Typing("x"), time.monotonic()
    keyboard.write(letters.strokes("a"))
    assert heard[0] - begun >= 0.28, "the first letter would be lost"
    begun = time.monotonic()
    keyboard.write(letters.strokes("b"))
    assert heard[2] - begun < 0.2, "the second one does not wait"
    keyboard.close()


def test_it_waits_as_long_as_the_programs_need(linux, monkeypatch):
    """A Raspberry Pi with much to do needs longer than usual. So we look whether somebody has opened the keyboard."""
    monkeypatch.setattr(hands, "READY", 0.1)
    monkeypatch.setattr(hands, "SETTLED", 0.1)
    monkeypatch.setattr(hands, "SLOW", 0.8)
    monkeypatch.setattr(hands.Typing, "_node", lambda self: "event7")
    write, heard, opens = hands.os.write, [], [time.monotonic() + 0.4]
    monkeypatch.setattr(hands.os, "write", lambda device, data: heard.append(time.monotonic()) or write(device, data))
    monkeypatch.setattr(hands, "_is_open", lambda node: node == "event7" and time.monotonic() >= opens[0])
    keyboard = hands.Typing("x")
    assert keyboard.write(letters.strokes("a")) and heard[0] >= opens[0] + 0.09
    keyboard.close()
    opens[0] = float("inf")
    assert not keyboard.write(letters.strokes("a")), "nobody has heard it, and the page says so"
    opens[0], count = 0.0, len(heard)
    assert keyboard.write(letters.strokes("a")) and len(heard) > count, "the next try looks again"
    keyboard.close()


def test_keys_that_are_held_wait_for_a_new_keyboard_too(linux, monkeypatch):
    monkeypatch.setattr(hands, "READY", 0.3)
    keyboard, begun = hands.Typing("x"), time.monotonic()
    keyboard.hold("one", set())
    assert time.monotonic() - begun < 0.2, "nothing is lost yet"
    keyboard.hold("one", {30})
    assert time.monotonic() - begun >= 0.28
    keyboard.close()


@pytest.mark.skipif(sys.platform != "linux", reason="only Linux tells who has opened what")
def test_who_has_opened_a_keyboard(tmp_path, monkeypatch):
    monkeypatch.setattr(hands, "OPEN", tmp_path)
    (tmp_path / "12" / "fd").mkdir(parents=True)
    (tmp_path / "12" / "fd" / "5").symlink_to("/dev/input/event7")
    assert hands._is_open("event7") and not hands._is_open("event70")


def test_the_keyboard_writes_letter_by_letter(linux, monkeypatch):
    monkeypatch.setattr(hands, "STROKE", 0)
    monkeypatch.setattr(hands, "READY", 0)
    keyboard = hands.Typing("x")
    assert keyboard.write(letters.strokes("Aa"))
    assert [event for event in linux.pressed if event[0]] == [(1, 42, 1), (1, 30, 1), (1, 30, 0), (1, 42, 0), (1, 30, 1), (1, 30, 0)], "Shift first, and last"
    keyboard.close()


def test_two_phones_at_one_keyboard(linux):
    keyboard = hands.Typing("x")
    keyboard.hold("one", {30})
    keyboard.hold("two", {31, 99999})
    keyboard.hold("one", set())
    assert [event for event in linux.pressed if event[0]] == [(1, 30, 1), (1, 31, 1), (1, 30, 0)], "one lets go, and the other one still holds"
    keyboard.close()


def test_the_mouse(linux):
    mouse = hands.Mouse("x")
    mouse.point(0.5, 1, ["left"])
    mouse.point(0.5, 1, [], -2)
    assert [event for event in linux.pressed if event[0]] == [(3, 0, 16384), (3, 1, 32767), (1, hands.BUTTONS["left"], 1), (1, hands.BUTTONS["left"], 0), (2, hands.WHEEL, -2)]
    mouse.close()
