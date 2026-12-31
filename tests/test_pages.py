"""What the pages do in a browser. Node.js runs their real scripts with a stand-in for the browser (browser.js)."""

import json
from pathlib import Path
import shutil
import statistics
import subprocess

import pytest

from pi_home.controls import HOME, read
from pi_home.server import WEB

NODE = shutil.which("node")
pytestmark = pytest.mark.skipif(NODE is None, reason="there is no Node.js")


NEWS = {"on": True, "app": "", "page": False, "hands": True, "display": True, "real": [], "controls": HOME, "loading": False, "colors": None, "asking": False, "came": 0, "hotspot": "", "supply": []}
NINTENDO = read({"name": "Super Nintendo", "buttons": {"a": "B", "b": "A", "x": "Y", "y": "X", "lb": "L", "rb": "R", "select": "Select", "start": "Start"}})


def visit(page, scene="", **news):
    """(what the page has asked for, what it has shown) in the scene of browser.js. ``news``: how things are at the Raspberry Pi in the beginning."""
    answer = subprocess.run([NODE, str(Path(__file__).with_name("browser.js")), str(WEB), page, scene or page, json.dumps(NEWS | news)], capture_output=True, encoding="utf-8", timeout=60, check=False)
    assert not answer.returncode, answer.stderr
    seen = json.loads(answer.stdout)
    return seen["asked"], seen["said"]


def between(asked, start, end):
    return [one for one in asked if start < one["at"] <= end]


@pytest.mark.parametrize("page", ["index", "network", "store", "storage", "files", "sound"])
def test_a_page_that_nobody_sees_asks_for_nothing(page):
    asked, _ = visit(page)
    assert len(between(asked, 0.1, 10)) >= 2, "it looks again and again while somebody sees it"
    assert not between(asked, 10, 609.9), "ten minutes in a pocket"
    assert between(asked, 609.9, 610), "and at once when somebody looks at it again"


def test_the_back_button_of_a_phone_leads_through_the_folders():
    """And not away from the page, which would stop what is on its way."""
    asked, said = visit("files")
    looked = [one["with"]["folder"] for one in asked if one.get("what") == "look"]
    assert looked[0] == "Music" != looked[2] == looked[1], "without a connection the folder stays that is on the page"
    assert not [one for one in asked if one.get("what") == "delete"], "going back is never a yes"
    assert said[:5] == [
        ["Music", 2, "folder", "All folders"], ["Album", 3, "folder", "All folders > Music"], ["a question", 3, "sure", "All folders > Music"], ["the answer is no", 3, "folder", "All folders > Music"],
        ["no connection", 3, "folder", "All folders > Music"],
    ]
    assert [one[:3] for one in said[5:7]] == [["all of them at once", 1, "folders"], ["one back", 2, "folder"]] and said[6][3] == "All folders"
    assert said[-1][:3] == ["and one more", 1, "folders"]


def test_what_somebody_can_do_with_a_file():
    asked, said = visit("files")
    said = said[7:-1]
    assert said[0][:3] == ["a file", 3, "one"]
    assert said[1:4] == ["/get/g One.mp3", 1, "20% of 5\u00a0MB"], "the browser gets it, and the page shows how far it is"
    assert said[4] == 0 and said[5].startswith("One.mp3 is on this device now.")
    assert said[6][:3] == ["a new name", 3, "sure"] and said[7:9] == ["One", "The ending .mp3 stays."]
    assert said[9][:3] == ["renamed", 2, "folder"] and said[10][:3] == ["not deleted", 3, "one"] and said[11][:3] == ["somebody else has deleted it", 2, "folder"]
    done = {one["what"]: one["with"] for one in asked if one.get("what") in ("get", "rename", "delete")}
    assert done == {"get": {"folder": "Music", "name": "One.mp3"}, "rename": {"folder": "Music", "name": "One.mp3", "new": "Two"}}


def holds(asked, start=0, end=9999):
    return [(one["at"], one["with"]) for one in between(asked, start - 0.01, end) if one.get("what") == "hold"]


def test_the_video_runs_only_while_somebody_sees_it():
    asked, said = visit("watch")
    assert said[0] == [True, True, ""] and said[1] == "" and 0 < 5 - said[2] <= 1.5, "the picture and the buttons are there, and the player stays close to the newest picture"
    films = [one for one in asked if one["address"].startswith("/live.mp4")]
    assert [(one["at"] < 1, one.get("end")) for one in films] == [(True, 12), (False, None)], "a phone in a pocket gets no video, and it begins again by itself"
    assert films[1]["at"] == 612


def test_a_button_is_held_as_long_as_the_finger_is_there():
    asked, _ = visit("watch")
    held = [(at, words["down"]) for at, words in holds(asked, 0, 670)]
    assert held[0] == (0, []), "the controller is there before the first press, because Linux needs a moment for a new one"
    held = [one for one in held if one[0] >= 5]
    first = [down for at, down in held if at < 6 and down]
    assert first[0] == ["right"] and all(down == ["a", "right"] for down in first[1:]) and len(first) >= 5 and max(at for at, down in held if down == ["right"] and at < 6) == 5, "a second one goes at once, and both are told again and again, or Pi Home would let go"
    assert {tuple(down) for at, down in held if 6.2 < at < 7} == {("right",)}, "one of them is let go"
    assert [down for at, down in held if 7 < at < 600][-1] == [] and not [at for at, _ in held if 7.2 < at < 612], "everything is let go when the page is not in front, and then it is quiet"
    later = [(at, down) for at, down in held if at > 612]
    assert len(later) == 3 and not any(down for _, down in later), "somebody who only looks for a while keeps the controller"


def test_a_short_tap_is_not_lost():
    asked, _ = visit("watch")
    tap = holds(asked, 670, 672.5)[:2]
    assert [words["down"] for _, words in tap] == [["x"], []] and 0 < tap[1][0] - tap[0][0] < 0.2, "it is down long enough for a game to see it"


def test_a_finger_on_the_picture_is_one_on_the_display():
    asked, _ = visit("watch")
    fingers = [words["fingers"] for _, words in holds(asked, 672.5) if "fingers" in words]
    lifted = fingers.index({})
    assert fingers[0] == {"5": [0.25, 0.5]} and fingers[lifted - 1] == {"5": [0.75, 0.5]} and not any(fingers[lifted:]), "it lands, and leaves where it was"
    assert 3 <= lifted <= 6, "not every step of it is told, only the newest place"


def test_the_buttons_go_while_there_is_something_better():
    _, said = visit("watch")
    assert said[3][:2] == [True, False], "a computer with a keyboard needs no buttons on the glass"
    assert said[4] == [True, True, ""], "but a finger on the picture does"
    assert said[5][:2] == [True, False] and said[5][2].startswith("A controller is there") and said[6] == [True, True, ""], "a real controller comes and goes"
    assert said[7][:2] == [True, False] and said[8] == [True, True, ""], "the same for a controller at the phone itself"
    asked, _ = visit("watch")
    alone = [words for _, words in holds(asked, 673) if "down" not in words]
    assert alone and all(words == {"fingers": {}} for words in alone), "and then this phone is no second player"


def test_every_kind_of_input_takes_the_buttons_away_and_a_touch_brings_them_back():
    _, said = visit("watch", "around")
    assert [one[0] for one in said] == ["controller", "keyboard", "mouse", "touch", "remote"]
    for name, gone, words, *others in said:
        assert gone and words.endswith("so the buttons are gone. Touch the picture to see them."), name
        assert others == [True, True, True, True], f"{name}: a touch brings them back, they stay until something changes, and are there again in the end"


def test_a_controller_at_the_phone_is_one_at_the_display():
    asked, _ = visit("watch")
    all_of_them = [words for _, words in holds(asked)]
    leaning = [words for words in all_of_them if words.get("sticks")]
    assert leaning[-1]["sticks"] == {"left": [0.5, 0]} and any(words["down"] == ["a"] for words in leaning)
    assert all_of_them[-1]["down"] == [] and all_of_them[-1]["sticks"] == {}, "once it is gone, nobody runs on"


def test_the_buttons_have_the_names_of_the_console_and_only_those_are_there():
    _, said = visit("watch", "fingers", app="Arcade", controls=NINTENDO)
    assert {key: words.strip() for key, words in said[0]} == NINTENDO["buttons"]


def test_nothing_lies_on_the_picture_of_a_menu():
    _, said = visit("watch", "shares", app="Arcade", controls=NINTENDO | {"menu": True})
    assert said == [[390, "up", "up", "up"], [568, "beside", "over", "low"], [844, "beside", "over", "low"], [1180, "low", "over", "low"]], "the menu, a game, and the menu for somebody with a controller"


def test_the_keyboard_is_there_before_the_first_letter():
    """Linux needs a moment for a new one, and the first letters would be lost."""
    asked, (before, there, seen, after) = visit("watch", "typing", app="Browser", controls=NINTENDO | {"menu": True})
    assert before and not there and after, "the field is there while an app wants a text"
    ready = next(one["at"] for one in asked if one.get("what") == "hold" and "keys" in one["with"])
    written = next(one["at"] for one in asked if one.get("what") == "write")
    assert ready <= seen < written
    assert not [one for one in asked if one["at"] > written + 1.5 and one.get("what") == "hold" and "keys" in one["with"]], "and nobody holds it when the app does something else"


def test_enter_never_sends_off_half_a_text():
    _, said = visit("watch", "lost", app="Browser", controls=NINTENDO | {"typing": True})
    assert [(name, texts) for name, texts, _, _ in said] == [
        ("all there", ["a", "\n"]), ("one letter that the keyboard does not have", ["caf\u00e9"]), ("Enter again", ["\n"]),
        ("the network is gone", ["news of today"]), ("Enter alone", []), ("three dots are one letter for a phone", ["ab\u2026", "\b\b\b"])]
    lines = {name: line for name, _, _, line in said}
    assert "has no \u00e9. If" in lines["one letter that the keyboard does not have"] and not lines["Enter again"]
    assert "Not every letter has arrived" in lines["the network is gone"] and "press Enter again" in lines["Enter alone"]


def test_nobody_can_read_a_password_on_the_phone():
    """Also if the field becomes one for a password only while somebody writes. Its line is another one, so that the keyboard of the phone learns nothing."""
    _, said = visit("watch", "secret", app="Browser", controls=NINTENDO | {"typing": True})
    steps = {one.pop("name"): one for one in said}
    usual, named, changed, letters, missing, closed, back, over = steps.values()
    assert (usual["kind"], usual["written"], usual["dots"], usual["sent"]) == ("text", "Ze", None, ["Ze"]), "nothing is different without a password"
    assert (changed["kind"], changed["written"], changed["known"], changed["usual"], changed["dots"]) == ("password", "", "", "", ""), "it hides, and what was written before is gone"
    assert "has no \u00e8" in named["line"] and "\u00e8" not in changed["line"], "also not one from before"
    assert changed["open"] and changed["lines"] == 1, "the keyboard stays open, and Enter still sends off, which it does not with two lines"
    assert (letters["dots"], letters["usual"], letters["sent"]) == ("\u2022" * 3, "", ["bra"]), "each letter arrives, and the phone shows a dot"
    assert "does not have all" in missing["line"] and "\u00e9" not in missing["line"] and missing["dots"] == "\u2022" * 3, "no message names a letter of a password"
    assert (closed["written"], closed["known"], closed["dots"]) == ("", "", ""), "closed is forgotten"
    assert (back["kind"], back["written"], back["known"], back["dots"], back["lines"], back["open"]) == ("text", "", "", None, 1, True), "and back again"
    assert (over["kind"], over["written"], over["known"], over["dots"], over["open"]) == ("text", "", "", None, False), "nothing is left of it"


def test_the_keyboard_of_a_computer_is_there_before_the_first_letter_as_well():
    _, said = visit("watch", "laptop", app="Arcade", controls=NINTENDO)
    (_, before), (_, letter), (_, held_back, line), (_, again) = said
    assert before == [""] and letter[:2] == ["", "h"], "it is told that there is a keyboard, and then the letter"
    assert held_back == [] and "press Enter again" in line and "Enter" in again


def test_the_player_stays_as_near_as_the_network_allows():
    _, (*said, (_, seen, dry, stops)) = visit("watch", "distance")
    found = {name: (seen, dry) for name, seen, dry in said}
    assert max(found["quiet"][0]) <= 0.1 and found["quiet"][1] == 0, "seconds behind, every ten seconds"
    assert max(found["busy"][0]) <= 0.2 and found["busy"][1] <= 2
    assert found["one stop"][1] == 1 and max(found["one stop"][0][5:]) <= 0.1, "twenty seconds later, all is as before"
    assert found["again and again"][1] == 4 and max(found["again and again"][0]) <= 0.15, "no distance would have been enough"
    assert max(found["slow in the beginning"][0]) <= 0.12, "that says nothing about the network"
    assert found["every three seconds"][1] <= 2 and max(found["every three seconds"][0]) <= 0.4, "there it stays far enough away"
    assert max(found["uneven"][0]) <= 0.25 and not found["uneven"][1]
    assert max(found["bad in the first ten seconds"][0][5:]) <= 0.16, "after a minute, nobody notices that any more"
    assert len(seen) == 1800 and len(stops) > 25 and len(dry) <= len(stops), "half an hour, and no hiccup costs more than itself"
    for begin in range(0, 1800, 300):
        assert statistics.median(seen[begin:begin + 300]) <= 0.12, "it does not go away little by little"
    late = [second for second, behind in enumerate(seen) if behind > 0.25 and not any(at <= second + 1 <= at + long + 6 for at, long in stops)]
    assert not late and sorted(seen)[1620] <= 0.2, "a few seconds after each hiccup all is as before"


def test_words_beside_a_menu_stand_one_below_the_other():
    _, said = visit("watch", "lists", app="Cinema", controls=NINTENDO | {"menu": True})
    kinds = [(lone, [group[1:] for side in sides for group in side if "stack" in group[0]], len(sides)) for lone, sides in said]
    assert kinds == [(False, [], 2), (False, [["x", "b", "a"]], 2), (False, [["b", "a"]], 2), (True, [["start", "b"]], 1)]


def test_the_speaker_says_whose_sound_it_is_and_leaves_the_tv_alone():
    _, (before, touched, off, on, changed) = visit("watch", "speaker", app="Arcade", controls=NINTENDO)
    assert before[:2] == ["Touch for sound", "Touch for sound"]
    assert touched == ["iPhone", "The sound of this iPhone is on", "The sound of this iPhone is on."]
    assert off == ["Phone", "The sound of this phone is off", "The sound of this phone is off. In the room it goes on as before."]
    assert on == ["Computer", "The sound of this computer is on", "The sound of this computer is on."]
    assert changed == 0, "nobody in the room hears a difference"


def test_nothing_covers_the_points_of_a_game():
    _, said = visit("watch", "bar", app="Arcade", controls=NINTENDO)
    seen = dict(said)
    assert "small line at the top" in seen.pop("the line")
    assert seen == {
        "a menu says nothing about it": True, "a game begins": False, "four seconds": False, "six seconds": True, "the line, upright": "", "turned": False, "a second after a press": True,
        "a touch on the line": False, "it can be read": False, "and goes again": True, "it also goes while somebody plays all the time": True}


def test_the_buttons_are_pale_while_an_app_is_loading():
    _, said = visit("watch", "loads", app="Browser", loading=True, controls=NINTENDO)
    assert said == [["loading", True, "Browser is starting"], ["ready", False, "Browser: Super Nintendo"], ["home, whatever it says", False, "Pi Home"]]


def test_in_a_film_the_buttons_go_and_a_tap_brings_them_back():
    _, said = visit("watch", "film", app="Cinema", controls=NINTENDO | {"film": True})
    assert dict(said) == {
        "at first": False, "later": True, "the first tap reaches the display": False, "after it": False, "the second one": True, "while a button is held": False, "after that": True, "in a game": False}


def test_a_finger_slides_from_one_button_to_the_next_and_two_can_be_down():
    asked, _ = visit("watch", "fingers", app="Arcade", controls=NINTENDO)
    steps = []
    for _, words in holds(asked, 1):
        if not steps or steps[-1] != words["down"]:
            steps.append(words["down"])
    assert steps[-1] == [], "other buttons have come, and nothing hangs"
    assert [step for step in steps if step][:4] == [["a"], ["b"], ["a", "b"], ["a"]] and steps[-2] == ["a", "b"], "between two of them it means both"


def test_the_page_tells_only_the_ways_in_that_there_are():
    _, said = visit("watch", "enter")
    assert said[0] == ["The display of the Raspberry Pi shows six letters and digits. Type them here."]
    assert said[1] == ["Arcade is on and has the display, so it cannot show a code at the moment.", "With the display"]
    assert said[2] == ["Somebody with the controller of the Raspberry Pi can let this device in.", "With the controller", "With the display"]
    assert said[3][0] == said[4][0] == "The Raspberry Pi has no display that could show a code." and said[3][1:] == said[4][1:] == ["With its own Wi-Fi", "With a controller"]
    assert "Join the Wi-Fi Pi" in said[5] and "password" in said[5]
    assert said[6][0] == "A phone or computer that is in already shows six letters and digits now. Type them here."
    assert said[7:] == [True, False], "nobody can say yes any more after a minute, and then the page offers to ask again"


def test_the_page_about_the_storage_asks_before_it_deletes():
    asked, said = visit("storage")
    assert said[:3] == ["Games,The system,Arcade", "Clean up: 1.0 GB can go", False]
    assert said[3:6] == [False, 0, "One moment \N{HORIZONTAL ELLIPSIS}"] and said[6:9] == [2, "14 MB, the largest first", True], "nothing of the folder before is there while it looks"
    assert said[9:11] == [False, "Delete 1 file, frees 5 MB"]
    assert said[11:15] == [False, "big.nes", "This frees 5 MB. It cannot be undone.", False], "nothing has gone before the answer"
    assert said[15:] == [False, "Delete \u201cPictures of games\u201d?", "Games show drawn covers. This frees 60 MB. Your files, saves and settings stay.", False, False]
    done = [(one["what"], one["with"]) for one in asked if one.get("what") in ("erase", "clear", "drop", "clean")]
    assert done == [("erase", {"path": "Games", "marks": "BBBBBBBB"}), ("clear", {"id": "arcade"}), ("drop", {"id": "arcade", "path": ".cache/arcade/moments"}), ("clean", {})]


def test_the_search_for_devices_ends_with_the_page():
    asked, _ = visit("bluetooth")
    assert between(asked, 0, 8.9) and not any(one["with"]["find"] for one in between(asked, 0, 8.9)), "an open page alone does not search"
    finding = [one["at"] for one in between(asked, 8.9, 30)]
    assert all(one["with"]["find"] for one in between(asked, 8.9, 30)) and finding[0] == 9
    assert max(b - a for a, b in zip(finding, finding[1:], strict=False)) <= 2, "it has to ask before the search ends by itself"
    assert not between(asked, 30, 59.9), "a page that nobody sees does not keep the search going"
    again = between(asked, 59.9, 259.9)
    assert again[0]["at"] == 60 and all(one["with"]["find"] == (one["at"] < 129) for one in again), "a search takes two minutes at most"


def test_what_the_page_about_bluetooth_shows():
    asked, said = visit("bluetooth")
    assert said[:4] == ["Pad is connected.", "Look for new devices", 1, 0], "the search ends once the controller is there"
    assert said[4:6] == [0, False], "it asks first whether to forget it"
    assert said[6] == "Forgetting Pad \N{HORIZONTAL ELLIPSIS}" and said[7] is False and said[8] == "", "nobody waits forever for news"
    assert [(one["what"], one["with"]["id"]) for one in asked if one["what"] in ("pair", "unpair")] == [("pair", "AA"), ("unpair", "AA")]
    assert said[9:13] == [1, "Other devices nearby (1)", False, True], "what most likely belongs to somebody else has a place of its own"
    assert said[13:] == ["Look for new devices", False], "headphones end the search, and can be tried"
    assert [one["with"]["id"] for one in asked if one["what"] == "test"] == ["EE"] and sum(one["with"].get("seek") is True for one in asked) == 3


def test_where_the_sound_comes_out_on_a_phone():
    asked, said = visit("sound")
    assert said == [
        "Automatic (TV):Chosen,TV or monitor (HDMI):,Audio jack:", "The sound comes out of: TV or monitor (HDMI)", "40%", False, "Automatic (TV):,TV or monitor (HDMI):,Audio jack:Chosen", "The sound comes out of: Audio jack",
        "30%", "This display takes no sound. Choose another output", "Off"]
    assert [one["with"] for one in asked if one.get("with")] == [{"output": "j"}, {"level": 30}, {"test": True}]
