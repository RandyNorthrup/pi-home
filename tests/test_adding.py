"""The panels about files, drawn into a hidden window."""

from types import SimpleNamespace

import pytest

from pi_home import adding, network, share
from test_screen import Net, go, labels, look, press, run, show as home  # noqa: F401

ENDING = ":8081/#PASSPASSPASSPASS"
WORDS = "ruba mito kesa nolu"


@pytest.fixture()
def show(home, monkeypatch):  # noqa: F811
    monkeypatch.setattr(share.socket, "gethostname", lambda: "pi2")

    def show(**facts):
        said = []
        files = SimpleNamespace(room=lambda: 21_400_000_000, coming=lambda: None)
        desk = SimpleNamespace(files=files, share=SimpleNamespace(now=share.Now(there=True), switch=lambda on, renew=False: said.append((on, renew))), ending=lambda: ENDING, said=said)
        screen = home(net=Net(**{"wifi": "Home", "wifi_address": "192.168.1.20", "hotspot": False, **facts}), desk=desk)
        return screen
    return show


def values(screen):
    return {choice.label: choice.value() for choice in screen.panel.choices if choice.value}


def test_from_the_settings_to_the_code_in_two_steps(show):
    screen = show()
    screen.settings_panel()
    assert values(screen)["Files"] == "Add with a phone or a PC", "how much is free is in the row of the storage, and two different numbers would only confuse"
    screen.desk.files.room = lambda: 0
    assert values(screen)["Files"] == "The card is full"
    screen.desk.files.room = lambda: 21_400_000_000
    go(screen, "Files")
    assert screen.panel.codes == (("Open the page", f"http://192.168.1.20{ENDING}", "192.168.1.20"),), "the code brings a phone in without typing"
    assert screen.panel.lines == ("Or open 192.168.1.20:8080 in a browser and choose Files.",)
    seen = look(screen)[262 - 100:262 + 140, 540:740]
    assert (seen.min(2) > 250).mean() > 0.3 and (seen.max(2) < 5).mean() > 0.2
    screen.net.change(hotspot=True, bluetooth="192.168.5.1")
    run(screen, 0.05)
    assert [text for _, text, _ in screen.panel.codes] == [f"http://192.168.1.20{ENDING}", "WIFI:T:WPA;S:Pi Home;P:EXAMPLE234;;", f"http://192.168.4.1{ENDING}"]
    assert "over Bluetooth: 192.168.5.1:8080" in screen.panel.lines[0]
    go(screen, "Back")
    assert screen.panel.title == "Settings" and screen.panel.choices[screen.panel.focus].label == "Files"


def test_from_the_panel_for_phones_as_well(show):
    screen = show()
    screen._phone()
    go(screen, "Add files")
    assert screen.panel.title.startswith("Add films")
    press(screen, "ESCAPE")
    assert screen.panel.title == "Choose with a phone"


def test_the_display_shows_what_arrives(show):
    screen = show()
    screen.adding.from_settings()
    screen.desk.files.coming = lambda: ("A very long name of a film that somebody has recorded.mkv", 0.439)
    run(screen, 0.05)
    assert screen.panel.lines == ("A very long name of a film that ... rded.mkv is arriving: 43%",)
    screen.settings_panel()
    assert values(screen)["Files"] == "Arriving"
    assert adding.brief("Short.mkv") == "Short.mkv" and len(adding.brief("x" * 180 + ".mkv")) <= 44


def test_turning_on_the_share_and_what_to_type(show):
    screen = show()
    screen.adding.from_settings()
    go(screen, "Share files in the network")
    assert labels(screen) == ["Share files in the network", "Back"] and values(screen) == {"Share files in the network": "Off"}
    press(screen, "RETURN")
    assert screen.desk.said == [(True, False)]
    screen.desk.share.now = share.Now(there=True, busy="Turning it on")
    run(screen, 0.05)
    assert screen.panel.lines[0].startswith("Turning it on.") and values(screen) == {"Share files in the network": "One moment"}
    screen.desk.share.now = share.Now(there=True, on=True, password=WORDS)
    run(screen, 0.05)
    assert values(screen) == {"Share files in the network": "On", "Type this on Windows": "\\\\pi2\\Files", "On a Mac or a phone": "smb://pi2.local/Files", "Name": "files", "Password": WORDS}
    look(screen)
    go(screen, "Help and a new password")
    assert "type 192.168.1.20 instead of pi2" in screen.panel.lines[-1]
    look(screen)
    go(screen, "Make a new password")
    assert screen.desk.said[1:] == [(True, True)] and screen.panel.title == "Share files in the network"
    go(screen, "Share files in the network")
    assert screen.desk.said[2:] == [(False, False)]
    go(screen, "Back")
    assert screen.panel.title.startswith("Add films")


@pytest.mark.parametrize(("now", "text"), [
    (share.Now(), "sudo pi-home/scripts/install.sh"), (share.Now(there=True, note=share.SAY[share.NO_PACKAGES]), "connected to the internet"),
    (share.Now(there=True, note=share.SAY[share.TAKEN]), "shares files already"), (share.Now(there=True, note=share.FAILED), "install.sh")])
def test_why_it_cannot_be_turned_on(show, now, text):
    screen = show()
    screen.desk.share.now = now
    screen.adding.share()
    assert text in " ".join(screen.panel.lines) and all(screen.pen.width(line, 23) <= 800 for line in screen.panel.lines)
    assert bool(screen.panel.choices[0].act) == now.there
    look(screen)


def test_without_any_network_the_panel_says_what_to_do(show):
    screen = show(wifi="", wifi_address="", hotspot=False)
    screen.adding.from_settings()
    assert "no network yet" in screen.panel.lines[0] and screen.pen.width(screen.panel.lines[0], 23) < 860
    assert adding.by_hand(network.Now(bluetooth="192.168.5.1")) == "Or open 192.168.5.1:8080 in a browser and choose Files."
    longest = adding.by_hand(network.Now(wifi_address="192.168.100.200", bluetooth="192.168.5.1"))
    assert longest == "In a browser: 192.168.100.200:8080, over Bluetooth: 192.168.5.1:8080" and screen.pen.width(longest, 23) < 860
    look(screen)


def test_a_home_screen_without_files_has_no_row_for_them(home):  # noqa: F811
    screen = home(net=Net())
    screen.settings_panel()
    assert "Files" not in labels(screen)
    screen._phone()
    assert labels(screen) == ["Close"]
