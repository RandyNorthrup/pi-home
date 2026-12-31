"""Which buttons a phone shows."""

import json
import os
from types import SimpleNamespace

import pytest

from pi_home import apps, controls, main
from pi_home.controls import EVERYTHING, Said, read
from pi_home.keys import Keyboard

GAME = {"name": "NES", "way": "cross", "buttons": {"a": "B", "b": "A", "start": "Start", "select+start": "Menu"}}


def test_what_an_app_asks_for_is_there_and_nothing_else():
    found = read(GAME)
    assert found["buttons"] == GAME["buttons"] and found["name"] == "NES" and found["rows"] == [] and not (found["look"] or found["typing"] or found["menu"])
    assert read({**GAME, "menu": True, "typing": True, "look": True, "rows": [["b", "a"]]}).items() >= {"menu": True, "typing": True, "look": True, "rows": [["b", "a"]]}.items()
    assert read({**GAME, "film": True})["film"] and not found["film"]
    assert read({"way": ""})["buttons"] == {}, "an app that is only touched"


def test_an_app_says_only_yes_or_no_about_a_password():
    assert read({**GAME, "typing": True, "secret": True})["secret"] is True
    assert read({**GAME, "typing": True})["secret"] is False and EVERYTHING["secret"] is False, "older apps do not know the word, and everything stays as it was"
    for wrong in "moon", 1, ["moon"], None:
        assert read({**GAME, "secret": wrong})["secret"] is False, "a text would go to every phone that is in"


def test_the_password_of_a_wifi_is_one_as_well():
    def told(keys):
        return main.Nearby(SimpleNamespace(app=None, stage=(SimpleNamespace(keys=keys),))).controls()
    password, name = Keyboard("Password", None, None, secret=True), Keyboard("Name", None, None)
    assert told(password)["secret"] and told(password)["typing"] and not told(name)["secret"] and told(name)["typing"] and told(None) == controls.HOME
    password.secret = False
    assert told(password)["secret"], "somebody has made it readable on the display, and not on every phone"


def test_an_app_that_still_loads_hears_nobody(tmp_path, monkeypatch):
    """A phone shows its buttons from the beginning, because it knows them. They are pale until a press does something."""
    now = [100.0]
    monkeypatch.setattr(main.time, "monotonic", lambda: now[0])
    home = SimpleNamespace(app=None, stage=(1, 2), said=Said(tmp_path), given=0.0)
    near = main.Nearby(home)
    assert not near.is_loading(), "the home screen hears everybody"
    home.app, home.given = SimpleNamespace(tells=False), 100.0
    now[0] += 9
    assert near.is_loading(), "its picture is still there, however long that takes"
    home.stage, home.given = None, now[0]
    assert near.is_loading(), "it has the display and draws its first picture"
    home.said.path.write_text(json.dumps(GAME), encoding="utf-8")
    assert not near.is_loading(), "now it says what its buttons do"
    home.said.forget()
    assert near.is_loading()
    now[0] += main.OPENS
    assert not near.is_loading(), "many apps never say anything about it"
    home.app = SimpleNamespace(tells=True)
    assert near.is_loading(), "this one has promised to: Browser needs 4 seconds on a Raspberry Pi 3, and a press before that is lost"
    now[0] += main.LOADING
    assert not near.is_loading(), "but not for ever"


@pytest.mark.parametrize("value", [None, [], "a", {"buttons": []}, {"way": "sideways"}, {"way": 3}])
def test_nonsense_gives_a_whole_controller(value):
    assert read(value) is None


def test_strange_words_do_no_harm():
    found = read({"name": "x" * 99, "buttons": {"a": "A very long word for a button", "b": 7, "x": " ", "home": "Out", "a+b+x": "Three", "y": "<b>\n\x07bold"}, "rows": [["a", "nothing"], ["x"]], "look": 1, "menu": "yes"})
    assert found["buttons"] == {"a": "A very long wo", "y": "<b> bold"} and len(found["name"]) == controls.NAME, "and no page leads home by itself"
    assert found["rows"] == [["a"]] and found["look"] is found["menu"] is False
    assert read({**GAME, "rows": [["a"]] * 9})["rows"] == []


def test_an_app_changes_its_buttons_while_it_runs(tmp_path):
    said = Said(tmp_path)
    assert said.controls(None) is EVERYTHING and said.controls(read(GAME)) == read(GAME) and not said.wants_page

    def write(text):
        fresh = said.path.with_suffix(".new")
        fresh.write_text(text, encoding="utf-8")
        os.replace(fresh, said.path)

    write(json.dumps({**GAME, "name": "SNES", "page": True}))
    assert said.controls(read(GAME))["name"] == "SNES" and said.wants_page
    write('{"name": "half')
    assert said.controls(None)["name"] == "SNES", "it is just being written"
    write(json.dumps({"buttons": 7}))
    assert said.controls(read(GAME))["name"] == "NES", "then what its pi-home.json says"
    write(json.dumps({**GAME, "name": "x" * controls.LARGEST}))
    assert said.controls(None) is EVERYTHING
    said.forget()
    assert not said.path.exists() and said.data == {} and not said.wants_page, "the next app begins without that"


def test_what_the_file_of_an_app_says(install):
    folder = install("Mine", page=False, controls=GAME, colors={"ground": "#140D21", "accent": "#FF68BA"})
    app = apps.read(folder / apps.MANIFEST)
    assert not app.page and app.controls["name"] == "NES" and app.colors == {"ground": "#140d21", "accent": "#ff68ba"}
    app = apps.read(install("Other") / apps.MANIFEST)
    assert app.page and app.controls is None and app.colors is None


@pytest.mark.parametrize("colors", [None, "red", {"ground": "#140d21"}, {"ground": "#140d21", "accent": "red; }"}, {"ground": "#f0f0f0", "accent": "#ff68ba"}, {"ground": "#14", "accent": 7}])
def test_colors_that_make_no_page(install, colors):
    assert apps.read(install("Mine", colors=colors) / apps.MANIFEST).colors is None, "or a bright one beside a film"
