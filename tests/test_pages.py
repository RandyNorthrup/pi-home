"""What the pages do in a browser. Node.js runs their real scripts with a stand-in for the browser (browser.js)."""

import json
from pathlib import Path
import shutil
import subprocess

import pytest

from pi_home.server import WEB

NODE = shutil.which("node")
pytestmark = pytest.mark.skipif(NODE is None, reason="there is no Node.js")


def visit(page):
    """(what the page has asked for, what it has shown) in the scene of browser.js."""
    answer = subprocess.run([NODE, str(Path(__file__).with_name("browser.js")), str(WEB), page], capture_output=True, encoding="utf-8", timeout=60, check=False)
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


def test_the_video_runs_only_while_somebody_sees_it():
    asked, said = visit("watch")
    assert said[:3] == [False, False, ""] and 0 < 5 - said[3] <= 1.5, "the picture and the buttons are there, and the player stays close to the newest picture"
    films = [one for one in asked if one["address"].startswith("/live.mp4")]
    assert [(one["at"] < 1, one.get("end")) for one in films] == [(True, 12), (False, None)], "a phone in a pocket gets no video, and it begins again by itself"
    assert films[1]["at"] == 612


def test_a_button_is_held_as_long_as_the_finger_is_there():
    asked, _ = visit("watch")
    held = [(one["at"], one["with"]["down"]) for one in asked if one.get("what") == "hold" and one["at"] < 670]
    assert held[0] == (0, []), "the controller is there before the first press, because Linux needs a moment for a new one"
    held = held[1:]
    first = [down for at, down in held if at < 6]
    assert first[0] == ["right"] and all(down == ["a", "right"] for down in first[1:]) and len(first) >= 5 and held[1][0] == 5, "a second one goes at once, and both are told again and again, or Pi Home would let go"
    assert {tuple(down) for at, down in held if 6.2 < at < 7} == {("right",)}, "one of them is let go"
    assert [down for at, down in held if 7 < at < 600][-1] == [] and not [at for at, _ in held if 7.2 < at < 612], "everything is let go when the page is not in front, and then it is quiet"
    later = [(at, down) for at, down in held if at > 612]
    assert len(later) == 3 and not any(down for _, down in later), "somebody who only looks for a while keeps the controller"


def test_a_short_tap_is_not_lost():
    asked, _ = visit("watch")
    late = [one for one in asked if one.get("what") == "hold" and 670 <= one["at"]]
    tap = [one for one in late if one["at"] < 672.5][:2]
    assert [one["with"]["down"] for one in tap] == [["x"], []] and 0 < tap[1]["at"] - tap[0]["at"] < 0.2, "it is down long enough for a game to see it"


def test_a_finger_on_the_picture_is_one_on_the_display():
    asked, _ = visit("watch")
    fingers = [one["with"]["fingers"] for one in asked if one.get("what") == "hold" and one["at"] > 672.5]
    lifted = fingers.index({})
    assert fingers[0] == {"5": [0.25, 0.5]} and fingers[lifted - 1] == {"5": [0.75, 0.5]} and not any(fingers[lifted:]), "it lands, and leaves where it was"
    assert 3 <= lifted <= 6, "not every step of it is told, only the newest place"


def test_the_buttons_go_while_there_is_a_real_controller():
    _, said = visit("watch")
    assert said[4:8] == [False, True, False, False], "they are there, then they are not and the page tells why, and then they are back"
    assert said[8:] == [True, False], "the same for a controller at the phone itself"
    asked, _ = visit("watch")
    alone = [one["with"] for one in asked if one.get("what") == "hold" and "down" not in one["with"]]
    assert alone == [{"fingers": {}}], "and then this phone is no second player"


def test_a_controller_at_the_phone_is_one_at_the_display():
    asked, _ = visit("watch")
    last = [one["with"] for one in asked if one.get("what") == "hold"][-1]
    before = [one["with"] for one in asked if one.get("what") == "hold" and one["with"].get("sticks")]
    assert before[-1]["sticks"] == {"left": [0.5, 0]} and any(one["down"] == ["a"] for one in before)
    assert last["down"] == [] and last["sticks"] == {}, "once it is gone, nobody runs on"


def test_the_page_about_the_storage_asks_before_it_deletes():
    asked, said = visit("storage")
    assert said[:3] == ["Games,The system,Arcade", "Clean up: 1.0 GB can go", False]
    assert said[3:6] == [False, 0, "One moment \N{HORIZONTAL ELLIPSIS}"] and said[6:9] == [2, "14 MB, the largest first", True], "nothing of the folder before is there while it looks"
    assert said[9:11] == [False, "Delete 1 file, frees 5 MB"]
    assert said[11:] == [False, "big.nes", "This frees 5 MB. It cannot be undone.", False], "nothing has gone before the answer"
    done = [(one["what"], one["with"]) for one in asked if one.get("what") in ("erase", "clear", "clean")]
    assert done == [("erase", {"path": "Games", "marks": "BBBBBBBB"}), ("clear", {"id": "arcade"}), ("clean", {})]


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
