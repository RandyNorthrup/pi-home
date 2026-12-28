"""Which keys write a letter, for a phone that is a keyboard.

A keyboard only has numbers for its keys. Which letter one of them writes depends on the
country that is set for the whole system (/etc/default/keyboard). libxkbcommon knows all
countries. Every program on the display that takes letters uses it as well. Where it is
missing, the keyboard counts as an American one.
"""

import ctypes
import functools
import logging
from pathlib import Path
import re

log = logging.getLogger(__name__)

FILE = Path("/etc/default/keyboard")
SHIFT, ALTGR = 42, 100
ENTER, ERASE = 28, 14
# What a browser calls the keys that write nothing.
NAMED = {
    "Escape": 1, "Backspace": ERASE, "Tab": 15, "Enter": ENTER, "Control": 29, "Shift": SHIFT, "Alt": 56, " ": 57, "CapsLock": 58,
    **{f"F{number}": 58 + number for number in range(1, 11)}, "F11": 87, "F12": 88,
    "Home": 102, "ArrowUp": 103, "PageUp": 104, "ArrowLeft": 105, "ArrowRight": 106, "End": 107, "ArrowDown": 108, "PageDown": 109, "Insert": 110, "Delete": 111, "Meta": 125, "ContextMenu": 127,
    "MediaPlayPause": 164, "AudioVolumeUp": 115, "AudioVolumeDown": 114, "AudioVolumeMute": 113,
}
ROWS = {2: ("1234567890-=", "!@#$%^&*()_+"), 16: ("qwertyuiop[]", "QWERTYUIOP{}"), 30: ("asdfghjkl;'`", 'ASDFGHJKL:"~'), 43: ("\\zxcvbnm,./", "|ZXCVBNM<>?")}
PLAIN = {letter: ((SHIFT,) if shift else ()) + (first + place,) for first, both in ROWS.items() for shift, row in enumerate(both) for place, letter in enumerate(row)}
LEVELS = (), (SHIFT,), (ALTGR,), (SHIFT, ALTGR)     # what is held for the four letters on a key
OLD = {"\u2018": "'", "\u2019": "'", "\u201c": '"', "\u201d": '"', "\u2013": "-", "\u2014": "-", "\u2026": "...", "\u00a0": " "}      # what phones make of plain letters by themselves
MOST = 400          # letters at once


def country(file=None):
    """{"MODEL", "LAYOUT", "VARIANT", "OPTIONS"} of the keyboards of this system."""
    try:
        return {name: value for name, value in re.findall(r'^\s*XKB(\w+)="?([^"\n]*)"?', (file or FILE).read_text(encoding="utf-8"), re.MULTILINE) if value}
    except (OSError, UnicodeDecodeError):
        return {}


def environment():
    """For apps, so that a keyboard writes the same letters in all of them."""
    return {f"XKB_DEFAULT_{name}": value for name, value in country().items() if name in ("MODEL", "LAYOUT", "VARIANT", "OPTIONS")}


class _Names(ctypes.Structure):
    _fields_ = [(name, ctypes.c_char_p) for name in ("rules", "model", "layout", "variant", "options")]


def _ask(words, library="libxkbcommon.so.0"):
    """{letter: keys} from libxkbcommon."""
    xkb = ctypes.CDLL(library)
    pointer, number = ctypes.c_void_p, ctypes.c_uint32
    for name, gives, *takes in (
        ("xkb_context_new", pointer, ctypes.c_int), ("xkb_keymap_new_from_names", pointer, pointer, ctypes.POINTER(_Names), ctypes.c_int),
        ("xkb_keymap_key_get_syms_by_level", ctypes.c_int, pointer, number, number, number, ctypes.POINTER(ctypes.POINTER(number))), ("xkb_keysym_to_utf32", number, number),
        ("xkb_keymap_num_levels_for_key", number, pointer, number, number), ("xkb_keymap_unref", None, pointer), ("xkb_context_unref", None, pointer),
    ):
        function = getattr(xkb, name)
        function.restype, function.argtypes = gives, takes
    context = xkb.xkb_context_new(0)
    if not context:
        raise OSError("no context")
    names = _Names(b"evdev", *(words.get(name, "").encode() or None for name in ("MODEL", "LAYOUT", "VARIANT", "OPTIONS")))
    keymap = xkb.xkb_keymap_new_from_names(context, ctypes.byref(names), 0)
    found = {}
    try:
        if not keymap:
            raise OSError("no such keyboard")
        for level, held in enumerate(LEVELS):
            for key in (*range(2, 14), *range(16, 28), *range(30, 42), *range(43, 54), 57, 86):
                symbols = ctypes.POINTER(number)()
                if level < xkb.xkb_keymap_num_levels_for_key(keymap, key + 8, 0) and xkb.xkb_keymap_key_get_syms_by_level(keymap, key + 8, 0, level, ctypes.byref(symbols)) == 1:
                    letter = xkb.xkb_keysym_to_utf32(symbols[0])
                    if letter > 31:
                        found.setdefault(chr(letter), (*held, key))
    finally:
        if keymap:
            xkb.xkb_keymap_unref(keymap)
        xkb.xkb_context_unref(context)
    return found


@functools.lru_cache(1)
def table():
    try:
        found = _ask(country())
    except (OSError, AttributeError) as error:
        log.info("the keyboard of a phone counts as an American one: %s", error)
        found = {}
    return found if "a" in found and "1" in found else {**PLAIN, " ": (57,)}


def held(names):
    """The keys that are down, from what a browser calls them. A letter brings its Shift along."""
    known, found = table(), set()
    for name in names:
        found.update((NAMED[name],) if name in NAMED else known.get(name, ()))
    return found


def strokes(text):
    """[keys that are pressed together] for a text. A line break is Enter, and \\b deletes. Letters that this keyboard does not have are left out."""
    known, text = table(), "".join(OLD.get(letter, letter) for letter in text[:MOST])
    own = {"\n": (ENTER,), "\b": (ERASE,), "\t": (15,)}
    return [keys for letter in text if (keys := own.get(letter) or known.get(letter))]


def lost(text):
    """The letters that this keyboard does not have."""
    known = table()
    return "".join(dict.fromkeys(letter for letter in text if letter not in known and letter not in OLD and letter not in "\n\b\t"))
