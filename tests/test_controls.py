"""Which buttons a phone shows."""

import json
import os

import pytest

from pi_home import apps, controls
from pi_home.controls import EVERYTHING, Said, read

GAME = {"name": "NES", "way": "cross", "buttons": {"a": "B", "b": "A", "start": "Start", "select+start": "Menu"}}


def test_what_an_app_asks_for_is_there_and_nothing_else():
    found = read(GAME)
    assert found["buttons"] == GAME["buttons"] and found["name"] == "NES" and found["rows"] == [] and not (found["look"] or found["typing"] or found["menu"])
    assert read({**GAME, "menu": True, "typing": True, "look": True, "rows": [["b", "a"]]}).items() >= {"menu": True, "typing": True, "look": True, "rows": [["b", "a"]]}.items()
    assert read({**GAME, "film": True})["film"] and not found["film"]
    assert read({"way": ""})["buttons"] == {}, "an app that is only touched"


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
