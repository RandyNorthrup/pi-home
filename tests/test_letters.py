"""Which keys write what somebody has typed on a phone."""

import ctypes.util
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
