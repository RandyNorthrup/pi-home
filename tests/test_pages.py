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


@pytest.mark.parametrize("page", ["index", "network", "store", "files"])
def test_a_page_that_nobody_sees_asks_for_nothing(page):
    asked, _ = visit(page)
    assert len(between(asked, 0.1, 10)) >= 2, "it looks again and again while somebody sees it"
    assert not between(asked, 10, 609.9), "ten minutes in a pocket"
    assert between(asked, 609.9, 610), "and at once when somebody looks at it again"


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
    assert said[:4] == ["Pad is connected.", "Find devices", 1, 0], "the search ends once the controller is there"
    assert said[4:6] == [0, False], "it asks first whether to forget it"
    assert said[6] == "Forgetting Pad \N{HORIZONTAL ELLIPSIS}" and said[7] is False and said[8] == "", "nobody waits forever for news"
    assert [(one["what"], one["with"]["id"]) for one in asked if one["what"] in ("pair", "unpair")] == [("pair", "AA"), ("unpair", "AA")]
