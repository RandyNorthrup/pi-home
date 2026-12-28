"""The panels about the card, drawn into a hidden window."""

from dataclasses import replace
from types import SimpleNamespace

import pygame
import pytest

from pi_home import storing
from pi_home.clean import Waste
from pi_home.storage import Hoard, Item, Listing, Now, Thing
from test_screen import look, press, run, show as home  # noqa: F401

GB, MB = 1_000_000_000, 1_000_000
WASTE = Waste("downloads", 284 * MB, root=True), Waste("caches", 44 * MB, ("Arcade", "Cinema", "the system")), Waste("packages", 80 * MB, ("kodi", "libkodi", "x", "y"), root=True)


class Fake:
    """A card that only writes down what somebody wants."""

    def __init__(self, *things, total=117 * GB, free=95 * GB, **facts):
        self.asked = []
        self.now = Now(total, free, tuple(sorted(things, key=lambda thing: -thing.size - thing.cache)), known=True, **facts)

    def change(self, **facts):
        self.now = replace(self.now, **facts)

    def look(self):
        pass

    def __getattr__(self, name):
        if name.startswith("_"):
            raise AttributeError(name)
        return lambda *words: self.asked.append((name, *words))


def items(*names, folder=False, start=0):
    return tuple(Item(name, (50 - at) * MB, 7 if folder else 1, folder, f"mark-{start + at}") for at, name in enumerate(names))


@pytest.fixture()
def card():
    return Fake(
        Thing("app", "app-0", "App 0", 1300 * MB, code=77 * MB, data=1223 * MB, cache=40 * MB), Thing("app", "app-1", "App 1", 74 * MB, code=74 * MB), Thing("home", "pi-home", "Pi Home", 9 * MB),
        Thing("folder", "Games", "Games", 17 * GB, 1234), Thing("folder", "Movies", "Movies"), waste=WASTE, helper=True)


@pytest.fixture()
def show(home, card):  # noqa: F811
    def show(**options):
        return home(storage=card, **options)
    return show


def labels(screen):
    return [choice.label for choice in screen.panel.choices]


def value(screen, label):
    choice = screen.panel.choices[labels(screen).index(label)]
    return choice.value() if choice.value else None


def go(screen, label):
    screen.panel.focus = labels(screen).index(label)
    press(screen, "RETURN")


def test_everything_at_one_glance(show, card):
    screen = show()
    screen.settings_panel()
    assert value(screen, "Storage") == "95.0 GB free"
    go(screen, "Storage")
    assert screen.panel.title == "Storage: 95.0 GB of 117.0 GB free" and labels(screen) == ["Games", "The system", "App 0", "App 1", "Pi Home", "Movies", "Clean up", "Back"]
    assert [value(screen, label) for label in labels(screen)[:-1]] == ["17.0 GB, 1,234 files", "3.2 GB", "1.3 GB", "74 MB", "9 MB", "Empty", "408 MB can go"]
    assert look(screen).mean() > 60
    go(screen, "The system")
    assert "leaves it alone" in screen.panel.lines[1]
    press(screen, "RETURN")
    go(screen, "Pi Home")
    assert labels(screen) == ["Back"]
    press(screen, "ESCAPE", "ESCAPE")
    assert screen.panel.title == "Settings" and screen.panel.choices[screen.panel.focus].label == "Storage"


@pytest.mark.parametrize("theme", ["light", "dark"])
def test_every_part_of_the_bar_has_its_color_and_its_words(show, card, theme):
    screen = show()
    screen.settings.theme = theme
    card.change(things=(Thing("app", "app-0", "App 0", 20 * GB), Thing("folder", "Games", "Games", 20 * GB, 3)), free=40 * GB, waste=(Waste("caches", 10 * GB),))
    screen.storing.from_settings()
    picture = look(screen)
    row = picture[round(720 / 2 - screen._size(screen.panel)[1] / 2 + 84 + storing.ABOVE + storing.BAR / 2)]
    assert [(abs(row[x].astype(int) - color).max() < 3) for x, color in zip((250, 380, 550, 730), storing.COLORS[theme], strict=True)] == [True] * 4


def test_the_first_time_it_says_that_it_counts(show, card):
    card.change(known=False, things=(), waste=())
    screen = show()
    screen.storing.from_settings()
    assert "Counting" in screen.panel.lines[0] and labels(screen) == ["Clean up", "Back"] and screen.panel.choices[screen.panel.focus].label == "Back"
    look(screen)
    card.change(things=(Thing("app", "app-0", "App 0", MB),))
    run(screen, 0.05)
    assert labels(screen)[0] == "App 0" and screen.panel.choices[screen.panel.focus].label == "Back", "the focus stays where it was"
    card.change(total=0, free=0)
    look(screen)
    assert screen.panel.title == "Storage"


def test_cleaning_up_says_before_and_after_what_it_frees(show, card):
    screen = show()
    screen.storing.from_settings()
    go(screen, "Clean up")
    assert not any(asked[0] == "clean" for asked in card.asked), "it asks first"
    assert labels(screen) == ["Downloaded packages, already installed", "Caches of Arcade, Cinema and the system", "Programs no app needs: kodi and 3 others", "Clean up now", "Back"]
    assert value(screen, "Clean up now") == "Frees 408 MB" and "saves and settings stay" in screen.panel.lines[0] and len(screen.panel.lines) == 1
    look(screen)
    press(screen, "RETURN")
    assert card.asked[-1] == ("clean",) and screen.panel.title.startswith("Storage")
    card.change(busy="Cleaning up")
    look(screen)
    assert screen.panel.lines[0].startswith("Cleaning up.") and value(screen, "Clean up") == "One moment"
    card.change(busy="", note="408 MB have been freed. 95.4 GB are free now.", waste=())
    look(screen)
    assert screen.panel.lines == ("408 MB have been freed. 95.4 GB are free now.",) and value(screen, "Clean up") == "Everything is tidy"


def test_without_the_helper_it_says_what_is_missing(show, card):
    card.change(helper=False)
    screen = show()
    screen.storing.from_settings()
    go(screen, "Clean up")
    assert "sudo pi-home/scripts/install.sh" in screen.panel.lines[1] and value(screen, "Downloaded packages, already installed") == "284 MB, not yet" and value(screen, "Clean up now") == "Frees 44 MB"
    look(screen)
    card.change(waste=WASTE[:1])
    look(screen)
    assert value(screen, "Clean up now") == "Nothing can go yet" and screen.panel.choices[screen.panel.focus].label == "Back"


def test_what_an_app_takes(show, card):
    screen = show()
    screen.storing.from_settings()
    go(screen, "App 0")
    assert [value(screen, label) for label in labels(screen)[:4]] == ["77 MB", "1.2 GB", "40 MB", "Frees 40 MB"] and "Uninstall" not in labels(screen), "without the store nobody can bring it back"
    look(screen)
    assert screen.panel.choices[screen.panel.focus].label == "Clear the cache"
    press(screen, "RETURN")
    assert card.asked[-1] == ("clear", "app-0")
    card.change(note="40 MB have been freed.", things=(Thing("app", "app-0", "App 0", 1300 * MB, code=77 * MB),))
    look(screen)
    assert labels(screen)[3:] == ["Back"] and screen.panel.focus == 3 and value(screen, labels(screen)[2]) == "Nothing" and screen.panel.lines == ("40 MB have been freed.",)
    card.change(things=())
    look(screen)
    assert screen.panel.title.startswith("Storage"), "it has gone meanwhile"


def test_what_took_a_night_only_goes_after_a_question(show, card):
    loss = "Games show drawn covers until the Raspberry Pi has tried them again. That takes several nights."
    screen, hoard = show(), Hoard(".cache/app-0/moments", "Pictures of games", loss, 60 * MB)
    card.change(things=(Thing("app", "app-0", "App 0", 1300 * MB, code=77 * MB, cache=40 * MB, costly=(hoard,)),))
    screen.storing.from_settings()
    go(screen, "App 0")
    assert value(screen, "Pictures of games") == "60 MB" and screen.panel.choices[screen.panel.focus].label == "Clear the cache"
    go(screen, "Pictures of games")
    assert screen.panel.title == "Delete \u201cPictures of games\u201d?" and " ".join(screen.panel.lines) == f"{loss} Your files, saves and settings stay."
    assert labels(screen) == ["Cancel", "Delete"] and value(screen, "Delete") == "Frees 60 MB"
    press(screen, "RETURN")
    assert screen.panel.title == "App 0" and "drop" not in [what for what, *_ in card.asked], "canceled"
    go(screen, "Pictures of games")
    go(screen, "Delete")
    assert card.asked[-1] == ("drop", "app-0", ".cache/app-0/moments") and screen.panel.title == "App 0"
    card.change(things=(Thing("app", "app-0", "App 0", 1240 * MB, code=77 * MB, costly=(replace(hoard, size=0),)),))
    look(screen)
    assert value(screen, "Pictures of games") == "Nothing" and next(choice for choice in screen.panel.choices if choice.label == "Pictures of games").act is None


def test_uninstalling_leads_back_here(show, card, tmp_path):
    from test_shop import Fake as Store
    screen = show(store=Store(tmp_path))
    screen.storing.from_settings()
    card.change(things=(Thing("app", "app-0", "App 0", 1300 * MB, code=77 * MB),))
    go(screen, "App 0")
    assert labels(screen)[-2:] == ["Uninstall", "Back"] and screen.panel.choices[screen.panel.focus].label == "Back", "a second press does not take the app away"
    go(screen, "Uninstall")
    assert screen.panel.title == "Uninstall App 0?"
    press(screen, "RETURN")
    assert screen.panel.title == "App 0", "canceled"
    go(screen, "Uninstall")
    go(screen, "Uninstall")
    assert screen.store.asked[-1] == ("remove", "app-0", False, False) and screen.panel.title.startswith("Storage")


@pytest.fixture()
def games(show, card):
    """The panel of a folder with two folders and many files."""
    screen = show()
    screen.storing.from_settings()
    go(screen, "Games")
    assert card.asked[-1] == ("open", "Games") and labels(screen) == ["One moment", "Back"]
    look(screen)
    found = items("Many", folder=True) + items(*(f"game {number}.nes" for number in range(30)), start=1)
    card.change(listings={"Games": Listing("Games", found, 17 * GB, 1031)})
    look(screen)
    return screen


def test_the_first_file_has_the_focus_once_they_are_counted(show, card):
    screen = show()
    screen.storing.from_settings()
    card.change(listings={"Games": Listing("Games", looking=True)})
    go(screen, "Games")
    run(screen, 0.05)
    assert labels(screen) == ["One moment", "Back"] and screen.panel.focus == 1
    card.change(listings={"Games": Listing("Games", items("a.nes", "b.nes"), MB, 2)})
    run(screen, 0.05)
    assert screen.panel.focus == 0
    press(screen, "DOWN", "DOWN")
    card.change(listings={"Games": Listing("Games", items("a.nes", "b.nes", "c.nes"), MB, 3)})
    run(screen, 0.05)
    assert screen.panel.choices[screen.panel.focus].label == "Back", "after that it stays where somebody has put it"


def test_deleting_several_files(games, card):
    assert labels(games)[0] == "Many" and labels(games)[-3:] == ["and 1,000 smaller ones", "Mark the files that you want to delete", "Back"] and value(games, "Many") == "50 MB, 7 files"
    press(games, "DOWN", "RETURN", "DOWN", "DOWN", "RETURN")
    assert labels(games)[-2] == "Delete 2 files" and value(games, "Delete 2 files") == "98 MB" and games.panel.choices[1].mark() and not games.panel.choices[2].mark()
    look(games)
    press(games, "RIGHT")
    assert games.panel.choices[games.panel.focus].label == "Delete 2 files"
    press(games, "LEFT")
    assert games.panel.choices[games.panel.focus].label == "game 2.nes"
    press(games, "RIGHT", "RETURN")
    assert games.panel.title == "Delete 2 files?" and games.panel.lines == ("\u201cgame 0.nes\u201d", "\u201cgame 2.nes\u201d", "This cannot be undone.") and labels(games) == ["Cancel", "Delete"] and games.panel.focus == 0
    look(games)
    press(games, "RETURN")
    run(games, 0.05)
    assert games.storing.marked == {"mark-1", "mark-3"} and not any(asked[0] == "erase" for asked in card.asked), "canceled, and the marks are still there"
    go(games, "Delete 2 files")
    go(games, "Delete")
    assert ("erase", "Games", ["mark-1", "mark-3"]) in card.asked and not games.storing.marked
    card.change(busy="Deleting 2 things")
    run(games, 0.05)
    assert labels(games)[-2] == "One moment", "not twice"


def test_deleting_a_folder(games, card):
    go(games, "Many")
    assert card.asked[-1] == ("open", "Games/Many")
    card.change(listings={**card.now.listings, "Games/Many": Listing("Games/Many", items("a.nes", start=100), MB, 1)})
    run(games, 0.05)
    assert labels(games) == ["a.nes", "Delete this whole folder", "Back"] and games.panel.focus == 0
    press(games, "RETURN")
    assert labels(games)[1] == "Delete 1 file"
    press(games, "RETURN")
    go(games, "Delete this whole folder")
    assert games.panel.title == "Delete this folder?" and games.panel.lines[0] == "\u201cMany\u201d with 7 files"
    press(games, "ESCAPE")
    assert games.panel.title == "Many"
    run(games, 0.05)
    go(games, "Delete this whole folder")
    go(games, "Delete")
    assert ("erase", "Games", ["mark-0"]) in card.asked and games.panel.title == "Games"
    press(games, "ESCAPE")
    assert games.panel.title.startswith("Storage") and games.panel.choices[games.panel.focus].label == "Games"


def test_a_folder_that_is_gone_or_empty(games, card):
    card.change(listings={"Games": Listing("Games", gone=True)})
    run(games, 0.05)
    assert labels(games)[0] == "This folder is not there any more"
    card.change(listings={"Games": Listing("Games")})
    look(games)
    assert labels(games)[0] == "Nothing is in here"
    asked = len(card.asked)
    card.change(listings={})
    run(games, 0.02)
    assert len(card.asked) > asked, "it is asked for again"


def test_a_long_list_with_a_mouse_or_a_finger(games):
    (_, x, up), (_, _, down) = games._arrows(games.panel)

    def click(x, y, button=1):
        run(games, 0.02, SimpleNamespace(type=pygame.MOUSEBUTTONDOWN, pos=(x, y), button=button))

    assert games.panel.first == 0
    for _ in range(3):
        click(x, down)
    assert games.panel.first >= 8 and look(games).any()
    for _ in range(20):
        click(x, down)
    seen = [number for number, _ in games._rows(games.panel)]
    assert seen[-3] == len(games.panel.choices) - 3 and len(seen) == 6, "it ends at the end"
    for _ in range(20):
        click(x, up)
    assert games.panel.first == 0
    games.panel.focus = 0
    click(x, up, 5)
    assert games.panel.focus == 1, "the wheel"
    number, (left, y, _, _) = games._rows(games.panel)[2]
    click(left, y)
    assert games.panel.choices[number].mark()


def test_the_line_on_the_home_screen(show, card):
    screen = show()
    before = look(screen)
    assert "card" not in [mark[0] for mark in screen.corner.marks()]
    card.change(line="Only 4.2 GB free", short=True)
    picture = look(screen)
    (mark, x), *_ = screen.corner.places()
    assert mark[0] == "card" and (picture[40:76, round(x) - 180:round(x) + 20] != before[40:76, round(x) - 180:round(x) + 20]).any()
    run(screen, 0.02, SimpleNamespace(type=pygame.MOUSEBUTTONDOWN, pos=(x - 100, 58), button=1))
    assert screen.panel.title.startswith("Storage") and ("seen",) in card.asked
    press(screen, "ESCAPE")
    assert screen.panel is None


def test_long_names():
    assert storing.brief("short.mkv") == "short.mkv" and storing.brief("x" * 100 + ".mkv").endswith("x.mkv") and len(storing.brief("x" * 100)) == 46
    assert storing.listed(()) == "" and storing.listed(["a"]) == "a" and storing.listed(["a", "b"]) == "a and b" and storing.listed(list("abcde")) == "a, b and 3 others"
