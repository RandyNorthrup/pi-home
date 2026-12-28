"""What lets a phone in that has no code."""

import pytest

from pi_home import asking
from pi_home.asking import Asking


@pytest.fixture()
def clock(monkeypatch):
    now = [1000.0]
    monkeypatch.setattr(asking.time, "monotonic", lambda: now[0])

    def go(seconds, *phones, at=None):
        """Time goes by, and these phones ask each second."""
        for _ in range(seconds):
            now[0] += 1
            for phone in phones:
                at.ask(phone)
    return go


def test_a_yes_is_for_the_only_phone_that_asks(clock):
    at = Asking()
    assert not at.agree() and at.ask("one") == 60 and at.agree()
    assert not at.waiting and not at.agree() and at.ask("one") == "yes", "the asking ends with it"
    assert at.ask("one") == 60 and at.waiting == 1, "once"


def test_nobody_comes_in_while_several_ask(clock):
    at = Asking()
    at.ask("one"), at.ask("two")
    assert at.waiting == 2 and not at.agree() and at.ask("one") != "yes" and at.ask("two") != "yes"
    clock(5, "one", at=at)
    assert at.waiting == 1 and at.agree() and at.ask("two") != "yes" and at.ask("one") == "yes", "the other one has been closed"


def test_only_for_a_minute(clock):
    at = Asking()
    at.ask("one")
    clock(59, "one", at=at)
    assert at.waiting == 1
    clock(1, "one", at=at)
    assert at.ask("one") == 0 and not at.agree() and at.ask("one") != "yes"
    assert at.ask("one", again=True) == 60 and at.agree(), "somebody has touched the button for it"


def test_a_page_that_is_closed_does_not_ask_any_more(clock):
    at = Asking()
    at.ask("one")
    clock(5)
    assert not at.agree() and at.ask("one") != "yes"


def test_a_yes_does_not_wait_for_long(clock):
    at = Asking()
    at.ask("one")
    assert at.agree()
    clock(11)
    assert at.ask("one") != "yes"


def test_a_crowd_does_not_fill_the_memory(clock):
    at = Asking()
    assert [at.ask(str(number)) for number in range(asking.MOST + 2)][-3:] == [60, 0, 0] and at.ask("0") == 60


def test_the_others_hear_of_a_new_one_for_a_while(clock):
    at = Asking()
    at.welcome("first", "A"), at.welcome("second", "B"), at.welcome("second", "B")
    assert at.came == 2 and at.news("first") == [(2, "B")] and at.news("known before") == [(1, "A"), (2, "B")] and at.news("second") == []
    assert at.put_out("second", 1) is None and at.put_out("second", 2) is None and at.put_out("first", 9) is None
    since = asking.time.monotonic()
    clock(1)
    assert at.put_out("first", 2) == "second" and at.is_out("second", since) and not at.is_out("first", since)
    clock(1)
    assert not at.is_out("second", asking.time.monotonic()), "it may come again, with a new code"
    clock(200)
    assert at.news("known before") == []
