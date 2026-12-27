"""The page of the store and the panels about apps, drawn into a hidden window."""

from dataclasses import replace
from types import SimpleNamespace

from PIL import Image
import pygame
import pytest

from pi_home import apps, store
from pi_home.shop import Shop, day, megabytes
from pi_home.storage import Thing
from pi_home.store import Cost, Mine, Now, Offer
from test_screen import look, press, run, show as home  # noqa: F401
from test_storing import Fake as Storage


def offer(number, name, version="1.0.0", **facts):
    return Offer(number, name, f"https://github.com/x/{number}", version, version[0] * 40, 1766600000, 5_000_000, "Something", "A longer text. " * 30, "a webcam", **facts)


class Fake:
    """A store that only writes down what somebody wants."""

    def __init__(self, folder):
        self.asked, self.weighed = [], set()
        offers = [offer(f"app-{number}", f"App {number}", "2.0.0") for number in range(7)] + [offer("pi-home", "Pi Home", "1.2.0")]
        mine = {f"app-{number}": Mine(f"app-{number}", f"App {number}", folder, "store", "1" * 40, 0, "1.0.0", (".app",)) for number in range(3)}
        mine["mine"] = Mine("mine", "My Own", folder)
        mine["pi-home"] = Mine("pi-home", "Pi Home", folder, "store", "1" * 40, 0, "1.1.0")
        self.now = Now(tuple(offers), mine, ("app-1", "pi-home"), 1.0)

    def change(self, **facts):
        self.now = replace(self.now, **facts)

    def look(self, now=False):
        self.asked.append(("look", now))

    def get(self, *numbers):
        self.asked.append(("get", *numbers))

    def weigh(self, *numbers, going=False):
        self.weighed |= {(number, going) for number in numbers}

    def remove(self, number, data=False, packages=False):
        self.asked.append(("remove", number, data, packages))

    def holds(self, number):
        return number in self.now.waiting

    def forget_note(self):
        self.change(note="")


@pytest.fixture()
def fake(tmp_path):
    return Fake(tmp_path)


@pytest.fixture()
def show(home, fake):  # noqa: F811
    def show(**options):
        return home(store=fake, **options)
    return show


def labels(screen):
    return [choice.label for choice in screen.panel.choices]


def go(screen, label):
    screen.panel.focus = labels(screen).index(label)
    press(screen, "RETURN")


def test_getting_an_app(show, fake):
    screen = show()
    assert [button[0] for button in screen.buttons] == ["Pi Store", "Phone", "Settings", "Power"]
    press(screen, "DOWN", "RETURN")
    assert screen.shop is not None and fake.asked == [("look", False)] and len(screen.shop.offers) == 7, "without Pi Home itself"
    press(screen, "DOWN", "RIGHT", "RIGHT")
    assert screen.shop.at == 4
    press(screen, "DOWN", "DOWN")
    assert screen.shop.at == 6 and look(screen).mean() > 100
    press(screen, "UP", "UP", "UP", "RIGHT", "DOWN", "RETURN")
    assert screen.shop.open == "app-3" and [label for label, _ in screen.shop.buttons(screen.shop.chosen())] == ["Get", "Back"]
    press(screen, "RETURN")
    assert fake.asked[-1] == ("get", "app-3")
    fake.change(waiting=("app-3", "app-1"), doing="Downloading App 3", share=0.4)
    before = look(screen)
    fake.change(share=0.9)
    assert (look(screen)[500:540, 700:1200] != before[500:540, 700:1200]).any(), "one can see how far it is"
    assert [label for label, _ in screen.shop.buttons(screen.shop.chosen())] == ["Back"]
    press(screen, "RETURN")
    assert screen.shop.open is None
    look(screen)
    press(screen, "ESCAPE")
    assert screen.shop is None
    look(screen)


def test_updating_starting_and_uninstalling_from_the_store(show, fake):
    screen = show()
    press(screen, "DOWN", "RETURN", "RIGHT", "RETURN")
    assert [label for label, _ in screen.shop.buttons(screen.shop.chosen())] == ["Update", "Start", "Uninstall", "Back"]
    press(screen, "RETURN")
    assert fake.asked[-1] == ("get", "app-1")
    press(screen, "RIGHT", "RIGHT", "RETURN")
    assert screen.panel.title == "Uninstall App 1?" and labels(screen) == ["Cancel", "Uninstall"]
    look(screen)
    press(screen, "RETURN")
    assert screen.panel is None and screen.shop.open == "app-1" and fake.asked[-1][0] != "remove"
    press(screen, "RIGHT", "RIGHT", "RETURN", "DOWN", "RETURN")
    assert fake.asked[-1] == ("remove", "app-1", False, False) and screen.panel is None and screen.shop is not None
    press(screen, "RIGHT", "RETURN")
    run(screen, 0.8)
    assert screen.result[0] == "start" and screen.result[1].id == "app-1"


def test_the_store_with_a_mouse(show, fake):
    screen = show()

    def point(x, y, click=0):
        run(screen, 0.05, SimpleNamespace(type=pygame.MOUSEMOTION, pos=(x, y)), *([SimpleNamespace(type=pygame.MOUSEBUTTONDOWN, pos=(x, y), button=click)] if click else []))

    point(round(screen._round_x(0)), 548, 1)
    assert screen.shop is not None
    x, y = screen.shop._card(3)
    point(x, y)
    assert screen.shop.at == 3 and screen.shop.open is None
    point(x, y, 1)
    assert screen.shop.open == "app-3"
    _, left, wide = screen.shop._places(screen.shop.chosen())[0]
    point(left + wide / 2, 584, 1)
    assert fake.asked[-1] == ("get", "app-3")
    point(84, 58, 1)
    assert screen.shop.open is None
    point(84, 58, 1)
    assert screen.shop is None


def test_the_store_without_the_internet(show, fake):
    fake.change(offers=(), mine={}, updates=())
    screen = show()
    press(screen, "DOWN", "RETURN")
    look(screen)
    press(screen, "RETURN")
    assert fake.asked[-1] == ("look", True)
    fake.change(note=store.OFFLINE, good=False)
    run(screen, 0.1)
    assert screen.news[0] == store.OFFLINE and screen.news[1] > 10 and fake.now.note == ""
    press(screen, "ESCAPE")
    assert screen.shop is None


def test_the_settings_know_all_apps(show, fake, tmp_path):
    screen = show()
    screen.settings_panel()
    assert labels(screen)[3:] == ["Network", "Apps", "Close"] and screen.panel.choices[4].value() == "2 updates"
    go(screen, "Apps")
    assert labels(screen) == ["Update everything", "App 0", "App 1", "App 2", "My Own", "Pi Home", "Look for updates", "Back"]
    assert [choice.value() for choice in screen.panel.choices[1:6]] == ["1.0.0", "Update to 2.0.0", "1.0.0", "Own copy", "Update to 1.2.0"]
    look(screen)
    press(screen, "RETURN")
    assert fake.asked[-1] == ("get", "app-1", "pi-home"), "itself last, because it starts again afterwards"
    fake.change(waiting=("app-1", "pi-home"), doing="Downloading App 1", share=0.25)
    run(screen, 0.05)
    assert screen.panel.lines == ("Downloading App 1 25 %",) and screen.panel.choices[2].value() == "25 %" and screen.panel.choices[5].value() == "Waiting"
    assert screen.panel.focus == 0 and labels(screen)[0] == "Update everything" and screen.panel.choices[0].value() == "Under way"
    asked = len(fake.asked)
    press(screen, "RETURN", "RETURN")
    assert screen.panel.title == "Apps" and len(fake.asked) == asked, "one press too many opens nothing and orders nothing"
    fake.change(waiting=(), doing="", updates=(), note="App 1 is now version 2.0.0.")
    run(screen, 0.05)
    assert screen.panel.lines == ("App 1 is now version 2.0.0.",) and screen.panel.choices[-2].value() == "All are the newest"
    assert screen.panel.focus == len(screen.panel.choices) - 2, "and not on an app"
    fake.change(failed=True)
    assert screen.panel.choices[-2].value() == "Not known right now"
    fake.change(failed=False)
    go(screen, "Pi Home")
    assert labels(screen) == ["Back"], "nobody uninstalls the home screen from here"
    press(screen, "ESCAPE")
    go(screen, "My Own")
    assert labels(screen) == ["Uninstall", "Back"] and "not come from" in screen.panel.lines[0]
    press(screen, "ESCAPE", "ESCAPE")
    assert screen.panel.title == "Settings" and screen.panel.choices[screen.panel.focus].label == "Apps"


def test_the_line_below_the_apps_says_how_to_go_back(show, monkeypatch):
    screen, said = show(), []
    screen.settings_panel()
    go(screen, "Apps")
    write = screen.pen.text
    monkeypatch.setattr(screen.pen, "text", lambda text, x, y, *rest, **more: said.append((text, y)) or write(text, x, y, *rest, **more))
    look(screen)
    assert screen.panel.most == 7 and ("OK", 680) in said and ("Back", 680) in said


def test_the_page_of_an_app_stays_if_the_list_changes(show, fake):
    screen = show()
    shop = Shop(screen)
    shop.obey("right")
    shop.obey("ok")
    assert shop.open == shop.chosen().id == "app-1"
    fake.change(offers=(offer("a-new-one", "A New One"), *fake.now.offers))
    assert shop.chosen().id == "app-1" and shop.at == 2
    shop.obey("ok")
    assert fake.asked[-1] == ("get", "app-1")
    fake.change(offers=tuple(one for one in fake.now.offers if one.id != "app-1"))
    shop.chosen()
    assert shop.open is None, "the store does not have it any more"


def test_uninstalling_asks_first_and_says_what_stays(show, fake, tmp_path):
    (tmp_path / "home" / ".app").write_text("")
    screen = show(storage=Storage(Thing("app", "app-0", "App 0", 9_000_000, data=2_000_000)))
    screen.care.show()
    go(screen, "App 0")
    go(screen, "Uninstall")
    assert labels(screen) == ["Cancel", "Uninstall", "Uninstall and delete what it remembers"] and screen.panel.focus == 0
    said = " ".join(screen.panel.lines)
    assert screen.panel.choices[2].value() == "2 MB" and "such as settings and saves, stays, unless" in said and "~/.app" in said and "Raspberry Pi OS" not in said
    look(screen)
    press(screen, "RETURN")
    assert screen.panel.title == "App 0" and not any(asked[0] == "remove" for asked in fake.asked)
    go(screen, "Uninstall")
    go(screen, "Uninstall and delete what it remembers")
    assert fake.asked[-2:] == [("remove", "app-0", True, False), ("look", False)] and screen.panel.title == "Apps"


def test_packages_only_go_after_somebody_has_read_that(show, fake):
    screen = show()
    screen.care.uninstall("app-0")
    assert ("app-0", True) in fake.weighed
    fake.change(goes={"app-0": (("kodi", "libkodi"), 300_000_000)})
    run(screen, 0.05)
    assert "What only this app needs from Raspberry Pi OS goes as well, 300 MB: kodi and libkodi." in " ".join(screen.panel.lines)
    look(screen)
    go(screen, "Uninstall")
    assert ("remove", "app-0", False, True) in fake.asked


def test_what_it_costs_is_there_before_somebody_gets_it(show, fake):
    screen = show(storage=Storage())
    press(screen, "DOWN", "RETURN", "DOWN", "RIGHT", "RETURN")
    before = look(screen)
    assert screen.shop.open == "app-3" and ("app-3", False) in fake.weighed
    fake.change(costs={"app-3": Cost(40_000_000, 90_000_000, 500_000_000)})
    assert (look(screen)[495:550, 520:1220] != before[495:550, 520:1220]).any() and screen.shop.buttons(screen.shop.chosen())[0][0] == "Get"
    fake.change(costs={"app-3": Cost(40_000_000, 90_000_000, 500_000_000, lacking=70_000_000)})
    assert screen.shop.buttons(screen.shop.chosen())[0][0] == "Make room"
    look(screen)
    press(screen, "RETURN")
    assert screen.panel.title.startswith("Storage") and fake.asked[-1][0] != "get"
    press(screen, "ESCAPE")
    assert screen.panel is None and screen.shop.open == "app-3"


def test_what_all_updates_cost(show, fake):
    screen = show(storage=Storage())
    screen.care.show()
    assert {("app-1", False), ("pi-home", False)} <= fake.weighed and screen.panel.choices[0].value() == "2 updates"
    fake.change(costs={"app-1": Cost(40_000_000, 0, 0, update=True), "pi-home": Cost(2_000_000, 0, 0, update=True)})
    assert screen.panel.choices[0].value() == "2 updates, up to 42 MB"
    fake.change(lacking=70_000_000)
    run(screen, 0.05)
    assert labels(screen)[0] == "Make room" and screen.panel.choices[0].value() == "70 MB are missing"
    go(screen, "App 1")
    look(screen)
    assert "Downloads up to 40 MB" in screen.panel.lines[1]
    fake.change(lacking=0)
    screen.care.show()
    go(screen, "Update everything")
    assert fake.asked[-1] == ("get", "app-1", "pi-home")


def test_an_app_that_is_being_updated_does_not_start(show, fake):
    screen = show()
    fake.change(waiting=("app-0",))
    press(screen, "RETURN")
    assert screen.leaving is None and "App 0 is not ready" in screen.news[0]
    screen.pads.idle = 170
    run(screen, 20)
    assert screen.saving < 0, "somebody waits for it"
    fake.change(waiting=())
    press(screen, "RETURN")
    assert screen.leaving is not None


def test_the_row_follows_what_is_installed(show, fake, install):
    screen = show()
    press(screen, "RIGHT", "RIGHT")
    folder = install("App 00", cover="c.png")
    Image.new("RGB", (64, 64), (9, 200, 90)).save(folder / "c.png")
    kept = screen.covers[2]
    screen.renew(apps.find())
    assert len(screen.covers) == 7 and screen.apps[screen.at].id == "app-2" and kept in screen.covers, "the focus stays where it was"
    look(screen)
    screen.renew([app for app in apps.find() if app.id != "app-2"])
    assert screen.at == 3 and screen.pen.gl.glGetError() == 0
    screen.renew([])
    assert screen.row == 1
    look(screen)
    press(screen, "RETURN")
    assert screen.shop is not None, "without apps the store has the focus"


def test_news_of_the_network_and_of_the_store_do_not_hide_each_other(show, fake):
    screen = show()
    fake.change(note="App 1 is installed.")
    run(screen, 1)
    assert screen.news[0] == "App 1 is installed." and 13 < screen.news[1] < 15
    run(screen, 15)
    assert screen.news[1] == 0


def test_words():
    assert megabytes(100) == "1 MB" and megabytes(40_200_000) == "40 MB" and megabytes(1_121_132_544) == "1.1 GB"
    assert day(1766600000) in ("December 24, 2025", "December 25, 2025")
