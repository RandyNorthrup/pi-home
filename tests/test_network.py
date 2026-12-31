"""Looking after the network, with a stand-in for NetworkManager."""

from dataclasses import replace
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import threading
import time
from types import SimpleNamespace

from air import Air
import pytest

from pi_home import keeper, network, nm
from pi_home.keeper import Keeper
from pi_home.settings import Settings

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "network.sh"


@pytest.fixture()
def start(tmp_path, monkeypatch):
    """Makes the air and somebody who looks after it."""
    folder = tmp_path / "net"
    folder.mkdir()
    monkeypatch.setattr(nm, "SYSTEM", folder)
    monkeypatch.setattr(keeper, "PROC", tmp_path / "route")
    monkeypatch.setenv("RUNTIME_DIRECTORY", str(tmp_path / "run"))

    def start(prepare=lambda air: None, *, how="automatic", is_new=lambda air: False, is_watched=lambda: False, **radios):
        air = Air(folder, **radios)
        prepare(air)
        monkeypatch.setattr(nm, "subprocess", SimpleNamespace(run=air.run, TimeoutExpired=subprocess.TimeoutExpired))
        monkeypatch.setattr(nm, "time", SimpleNamespace(sleep=air.sleep))
        monkeypatch.setattr(keeper, "time", SimpleNamespace(sleep=air.sleep, monotonic=lambda: air.now))
        monkeypatch.setattr(nm, "_is_usb", lambda name: name in air.usb)
        settings = Settings()
        settings.change(hotspot=how)
        keep = Keeper(settings, clock=lambda: air.now, is_new=lambda: is_new(air), is_watched=is_watched)
        air._by_itself()

        def run(seconds):
            until = air.now + seconds
            while air.now < until:
                keep.step()
                air.sleep(1)
            return keep.now

        return air, keep, run

    return start


ONE = {"radios": ("wlan0",), "usb": ()}


def home(air):
    air.net("Home; 5:\\", "correct horse")


# -- understanding nmcli ------------------------------------------------------------------------
def test_fields_with_colons_and_backslashes():
    assert nm.split(r" :Home; Net\: 5\\:486F:100") == [" ", "Home; Net: 5\\", "486F", "100"]
    assert nm.split("") == [""] and nm.split("a::b:") == ["a", "", "b", ""]


def test_a_list_of_wifis(start):
    def prepare(air):
        air.net("Home; 5:\\", "x" * 8, signal=40)
        air.net("Café ☕", signal=90, channel=1)
        air.net("Work", signal=60, security="WPA2 802.1X")
        air.net("Old", signal=5, security="WEP")
        air.net("New", signal=30, security="WPA3")
        air.net("Both", signal=31, security="WPA2 WPA3")
        air.net("Latin \udce9", signal=10)
        air.net("\0\0\0", signal=99)

    start(prepare)
    found = {place.ssid: place for place in nm.look("wlan1")}
    assert list(found)[:2] == ["Café ☕", "Work"] and "\0\0\0" not in found, "the strongest first, and none without a name"
    assert [found[name].lock for name in ("Café ☕", "Home; 5:\\", "Work", "Old", "New")] == ["", "password", "other", "other", "password"]
    assert found["New"].sae and not found["Both"].sae and found["Café ☕"].channel == 1
    assert nm.readable("Latin \udce9") == "Latin é" and nm.readable("a\nb") == "a\N{REPLACEMENT CHARACTER}b"


def test_the_same_name_counts_once():
    answer = "41:10:WPA2:1:A\n41:80:WPA2:36:A\n:99:WPA2:6:\n41:50:WPA2:6:A\n"
    assert _with(answer, lambda: nm.look("wlan0")) == [nm.Place("A", 80, "password", 36)]


def _with(answer, act):
    before = nm.subprocess
    nm.subprocess = SimpleNamespace(run=lambda *_a, **_k: subprocess.CompletedProcess([], 0, answer, ""), TimeoutExpired=subprocess.TimeoutExpired)
    try:
        return act()
    finally:
        nm.subprocess = before


# As NetworkManager 1.52.1 has written it.
SHOWN = """GENERAL.DEVICE:wlan0
GENERAL.TYPE:wifi
GENERAL.HWADDR:B6:0E:1D:8B:D7:E3
GENERAL.STATE:100 (connected)
GENERAL.CON-UUID:480294dc-08fd-426e-87a4-bdd5aed7db40
WIFI-PROPERTIES.AP:yes
IP4.ADDRESS[1]:192.168.50.81/24
IP4.ADDRESS[2]:10.1.1.1/24
IP4.GATEWAY:192.168.50.1

GENERAL.DEVICE:p2p-dev-wlan0
GENERAL.TYPE:wifi-p2p
GENERAL.HWADDR:
GENERAL.STATE:30 (disconnected)
GENERAL.CON-UUID:

GENERAL.DEVICE:ens3
GENERAL.TYPE:ethernet
GENERAL.HWADDR:52:54:00:12:34:56
GENERAL.STATE:10 (unmanaged)
GENERAL.CON-UUID:
WIRED-PROPERTIES.CARRIER:on
IP4.ADDRESS[1]:10.0.2.15/24
IP4.GATEWAY:10.0.2.2
"""


def test_what_counts_as_connected():
    def card(kind, state, address="192.168.1.2/24"):
        device = nm.Device("x", kind, state, address=address)
        return device.on, device.busy

    assert card("wifi", 100) == (True, False) and card("wifi", 70) == (False, True)
    assert card("wifi", 100, "") == card("wifi", 110) == (False, True), "it has just gone, or is just ending"
    assert card("ethernet", 70) == (True, False) and card("ethernet", 70, "") == (False, True), "a fixed address"
    assert card("wifi", 30, "") == card("wifi", 20, "") == (False, False)


def test_the_network_cards():
    (radio,) = _with(SHOWN, nm.devices)
    assert (radio.name, radio.state, radio.on, radio.address, radio.gateway, radio.mac, radio.can_ap) == ("wlan0", 100, True, "192.168.50.81/24", "192.168.50.1", "B6:0E:1D:8B:D7:E3", True)


@pytest.mark.skipif(sys.platform == "win32", reason="links in /sys")
def test_the_built_in_radio_is_not_at_the_usb(tmp_path, monkeypatch):
    monkeypatch.setattr(nm, "SYSTEM", tmp_path)
    for name, place in ("wlan0", "platform/soc/3f300000.mmcnr/mmc1"), ("wlan1", "platform/soc/usb1/1-1/1-1.3"):
        (tmp_path / place).mkdir(parents=True)
        (tmp_path / name).mkdir()
        (tmp_path / name / "device").symlink_to(tmp_path / place)
    assert not nm._is_usb("wlan0") and nm._is_usb("wlan1") and not nm._is_usb("gone")


def test_a_password_is_never_in_a_command(start):
    air, _, _ = start(home)
    number = nm.add("Home; 5:\\", "correct horse")
    assert air.cons[number]["psk"] == "correct horse" and not any("correct" in said for said in air.said)
    number = nm.add("Home; 5:\\", " spaces ")
    assert air.cons[number]["psk"] == hashlib.pbkdf2_hmac("sha1", b" spaces ", b"Home; 5:\\", 4096, 32).hex(), "the editor of nmcli would cut the spaces off"
    with pytest.raises(nm.Trouble):
        nm.add("Home; 5:\\", "short")
    assert len(air.cons) == 3, "what cannot be saved is gone again"


def test_when_nmcli_does_not_answer(monkeypatch):
    def run(*_, timeout, **__):
        raise subprocess.TimeoutExpired("nmcli", timeout)

    monkeypatch.setattr(nm, "subprocess", SimpleNamespace(run=run, TimeoutExpired=subprocess.TimeoutExpired))
    with pytest.raises(nm.Trouble) as caught:
        nm.ask("device")
    assert caught.value.why == "slow" and nm.guests("wlan0") == 0
    monkeypatch.setattr(nm, "subprocess", subprocess)
    monkeypatch.setattr(nm, "NMCLI", "there-is-no-such-program")
    with pytest.raises(nm.Trouble):
        nm.ask("device")


# -- the hotspot ---------------------------------------------------------------------------------------
def test_without_any_network_the_hotspot_comes_at_once(start):
    air, _, run = start(home)
    now = run(6)
    assert air.hotspot == "wlan0" and now.hotspot and now.ready and (now.ssid, now.password) == ("Pi; Home", "hot: pass"), "on the built-in radio"
    assert now.radios == 2 and now.can_look and not now.wifi


def test_a_cable_to_a_computer_is_no_network_but_one_to_a_router_is(start):
    _, _, run = start(lambda air: air.plug())
    now = run(6)
    assert now.hotspot and (now.cable, now.cable_address) == ("direct", "192.168.88.2")
    air, _, run = start(lambda air: air.plug("192.168.1.50/24", "192.168.1.1"))
    now = run(120)
    assert not now.hotspot and now.cable == "on" and now.lan == ["192.168.1.50:8080"] and not air.hotspot


def test_a_fixed_address_beside_a_router_that_never_answers(start):
    """NetworkManager then says "connecting" for as long as the cable is there, and the address works all the time."""
    def prepare(air):
        air.plug()
        air.cable.state = 70

    air, _, run = start(prepare)
    now = run(20)
    assert (now.cable, now.cable_address) == ("direct", "192.168.88.2") and now.hotspot
    before = len(air.said)
    run(300)
    assert len(air.said) - before < 100
    air.cable.address = ""
    assert run(40).cable == "waiting"
    before = len(air.said)
    run(60)
    middle = len(air.said)
    run(60)
    assert middle - before > 2 * (len(air.said) - middle), "after a minute nobody expects anything soon"


def test_a_known_wifi_gets_time_to_come_back(start):
    air, _, run = start(lambda air: air.cons.update({"h": {"id": "Home", "ssid": "Home", "mode": "sta", "psk": "12345678", "auto": True, "hidden": False}}))
    assert not run(40).hotspot
    assert run(10).hotspot, "after the start of the Raspberry Pi it takes a little longer"
    air.net("Home", "12345678")
    now = run(20)
    assert now.wifi == "Home" and air.joined == {"wlan1": "Home"} and now.hotspot, "the second radio joins, and the hotspot stays for a moment"
    now = run(30)
    assert not now.hotspot and now.lan == ["192.168.1.25:8080"]
    del air.nets["Home"]
    assert not run(25).hotspot and run(10).hotspot


def test_nobody_is_thrown_out_of_the_hotspot(start):
    air, keep, run = start(home)
    run(5)
    air.guests = 2
    keep.join("Home; 5:\\", "correct horse")
    now = run(300)
    assert now.wifi and now.hotspot and now.guests == 2, "phones are in it"
    air.guests = 0
    run(20)
    air.guests = 1
    assert run(60).hotspot, "somebody has come back in time"
    air.guests = 0
    assert not run(45).hotspot


def known(air):
    """The Raspberry Pi has joined this Wi-Fi before."""
    air.net("Home", "12345678")
    air.cons["h"] = {"id": "Home", "ssid": "Home", "mode": "sta", "psk": "12345678", "auto": True, "hidden": False}


def for_a_while(air):
    return air.now < 1000 + 900


def test_without_a_display_the_hotspot_also_comes_beside_the_wifi(start, caplog):
    caplog.set_level("INFO")
    air, _, run = start(known, is_new=for_a_while, **ONE)
    now = run(30)
    assert now.wifi == "Home" and now.hotspot and air.hotspot == "ap0", "the Wi-Fi stays"
    assert sum("no display" in line.message for line in caplog.records) == 1
    assert run(840).hotspot
    now = run(100)
    assert not now.hotspot and now.wifi == "Home", "nobody is in it, and the time is over"
    assert not run(300).hotspot


def test_it_stays_for_who_is_in_it_and_never_means_never(start):
    air, _, run = start(known, is_new=for_a_while, **ONE)
    run(30)
    air.guests = 1
    assert run(1200).hotspot
    air.guests = 0
    assert not run(60).hotspot
    _, _, run = start(known, is_new=for_a_while, how="never", **ONE)
    assert not run(600).hotspot


def test_with_a_display_it_does_not_come_beside_the_wifi(start):
    _, _, run = start(known, **ONE)
    assert not run(600).hotspot


def test_beside_the_wifi_it_comes_only_once(start):
    _, keep, run = start(known, is_new=for_a_while, **ONE)
    assert run(30).hotspot
    keep.choose("never")
    assert not run(10).hotspot
    keep.choose("automatic")
    assert not run(300).hotspot, "somebody has ended it"


def test_it_interrupts_nobody_who_is_watching_over_the_wifi(start):
    watched = [True]
    air, _, run = start(known, is_new=for_a_while, is_watched=lambda: watched[0], **ONE)
    assert not run(300).hotspot and not air.lost
    watched[0] = False
    assert run(20).hotspot
    _, _, run = start(lambda air: air.plug("192.168.1.50/24", "192.168.1.1"), is_new=for_a_while, is_watched=lambda: True, **ONE)
    assert run(20).hotspot, "over the cable they notice nothing"


def test_a_radio_that_cannot_do_both_keeps_the_wifi(start):
    def prepare(air):
        known(air)
        air.twins = False

    air, _, run = start(prepare, is_new=for_a_while, **ONE)
    now = run(600)
    assert now.wifi == "Home" and not now.hotspot
    assert sum("interface add" in said for said in air.said) <= 1, "and it is tried only once"


def test_always_and_never(start):
    air, keep, run = start(lambda air: air.plug("192.168.1.50/24", "192.168.1.1"))
    assert not run(5).hotspot
    keep.choose("always")
    assert run(4).hotspot and Settings().hotspot == "always" and run(200).hotspot
    keep.choose("never")
    assert not run(4).hotspot
    air.cable.state, air.cable.gateway = 20, ""
    assert not run(300).hotspot


def test_a_hotspot_that_does_not_start_is_tried_again_less_and_less_often(start):
    air, _, run = start()
    air.hotspots = False
    run(400)
    tries = sum("connection up pi-hotspot" in said for said in air.said)
    assert 4 <= tries <= 7
    air.hotspots = True
    assert run(310).hotspot


def test_no_radio_and_a_radio_that_cannot_be_a_hotspot(start):
    assert run_quietly(start, radios=(), usb=()).radios == 0

    def weak(air):
        air.radios["wlan0"].ap = False

    air, _, run = start(weak)
    assert run(10).hotspot and air.hotspot == "wlan1"


def test_a_radio_that_is_plugged_in_again_brings_the_hotspot_at_once(start, caplog):
    air, _, run = start(**ONE)
    assert run(10).hotspot
    radio = air.radios.pop("wlan0")
    shutil.rmtree(air.folder / "wlan0")
    assert not run(900).hotspot
    assert caplog.text.count("no radio can do that") == 1
    radio.state, radio.con = 30, ""
    air.radios["wlan0"] = radio
    air._file("wlan0")
    assert run(6).hotspot


def run_quietly(start, **radios):
    _, _, run = start(**radios)
    return run(20)


# -- joining, with two radios -----------------------------------------------------------------------------
def test_both_at_once_with_two_radios(start):
    air, keep, run = start(home, how="always")
    run(5)
    keep.join("Home; 5:\\", "correct horse")
    assert keep.now.busy == "Joining Home; 5:\\"
    now = run(5)
    assert air.joined == {"wlan1": "Home; 5:\\"} and air.hotspot == "wlan0" and now.hotspot and not now.busy
    assert now.note == "Connected to Home; 5:\\." and now.good and now.wifi_address == "192.168.1.25" and "Home; 5:\\" in now.known
    assert next(con for con in air.cons.values() if con["mode"] == "sta")["auto"], "from now on it comes back by itself"
    assert "connection down" not in " ".join(air.said), "the hotspot has not even noticed"


def test_a_wrong_password_leaves_nothing_behind(start):
    def prepare(air):
        home(air)
        air.net("Before", "87654321")
        air.cons["b"] = {"id": "Before", "ssid": "Before", "mode": "sta", "psk": "87654321", "auto": True, "hidden": False}

    air, keep, run = start(prepare, how="always")
    run(3)
    keep.join("Home; 5:\\", "wrong password")
    now = run(2)
    assert now.note == "The password of Home; 5:\\ is not right." and not now.good
    assert set(air.cons) == {"hot-1", "b"} and now.wifi == "Before", "the Wi-Fi from before is back"


@pytest.mark.parametrize("change, words", [
    (lambda air: air.nets.clear(), "is not in reach"),
    (lambda air: setattr(air.nets["Home; 5:\\"], "router", None), "has not given this Raspberry Pi an address"),
    (lambda air: setattr(air, "rights", False), "may not change the network"),
])
def test_other_reasons(start, change, words):
    air, keep, run = start(home)
    run(5)
    change(air)
    keep._places = []
    keep.join("Home; 5:\\", "correct horse")
    now = run(2)
    assert words in now.note and not now.good and len(air.cons) == 1 and now.hotspot


def test_a_new_password_replaces_the_old_one(start):
    air, keep, run = start(home)
    keep.join("Home; 5:\\", "correct horse")
    run(3)
    air.nets["Home; 5:\\"].password = "battery staple"  # noqa: S105 - invented
    air.radios["wlan1"].state, air.radios["wlan1"].con = 30, ""
    keep.join("Home; 5:\\")
    assert "password" in run(2).note, "the saved one is wrong now"
    assert len(air.cons) == 2, "but it is not thrown away"
    keep.join("Home; 5:\\", "battery staple")
    assert run(3).wifi and [con["psk"] for con in air.cons.values()] == ["hot: pass", "battery staple"]
    keep.forget("Home; 5:\\")
    now = run(3)
    assert not now.wifi and not now.known and len(air.cons) == 1


def test_the_wifi_moves_to_the_other_radio_when_the_hotspot_is_wanted(start):
    def prepare(air):
        air.net("Home", "12345678")
        air.cons["h"] = {"id": "imager", "ssid": "Home", "mode": "sta", "psk": "12345678", "auto": True, "hidden": False}

    air, keep, run = start(prepare)
    run(5)
    assert air.joined == {"wlan0": "Home"}
    keep.choose("always")
    now = run(10)
    assert air.joined == {"wlan1": "Home"} and air.hotspot == "wlan0" and now.wifi and now.hotspot


def test_a_name_that_is_not_utf8(start):
    air, keep, run = start(lambda air: air.net("Cal\udce9", "12345678"))
    keep.look()
    run(4)
    keep.join("Cal\udce9", "12345678")
    now = run(3)
    assert now.wifi == "Calé" and now.known == {"Calé"} and list(air.joined.values()) == ["Cal\udce9"]
    keep.join("Cal\udce9", "12345678")
    run(3)
    assert len(air.cons) == 2, "it replaces the first one"
    keep.forget("Cal\udce9")
    now = run(3)
    assert not now.wifi and len(air.cons) == 1


def test_hidden_and_open_ones_and_the_kind_that_only_knows_wpa3(start):
    def prepare(air):
        air.net("Open")
        air.net("Three", "12345678", security="WPA3")

    air, keep, run = start(prepare)
    run(4)
    keep.look()
    run(2)
    keep.join("Open")
    assert run(3).wifi == "Open"
    keep.join("Three", "12345678")
    assert run(3).wifi == "Three" and next(con for con in air.cons.values() if con["ssid"] == "Three")["key"] == "sae"
    keep.join("Secret", "12345678", hidden=True)
    run(3)
    assert "802-11-wireless.hidden yes" in " ".join(air.said)


# -- a single radio ------------------------------------------------------------------------------------------
def test_one_radio_leaves_the_hotspot_to_join(start):
    air, keep, run = start(home, **ONE)
    now = run(6)
    assert now.hotspot and not now.can_look and [place.ssid for place in now.places] == ["Home; 5:\\"], "the list is from before"
    keep.join("Home; 5:\\", "correct horse")
    now = run(20)
    assert now.wifi and not now.hotspot and now.can_look and not now.limit


def test_after_a_wrong_password_the_hotspot_is_back_at_once(start):
    air, keep, run = start(home, **ONE)
    run(6)
    keep.join("Home; 5:\\", "wrong password")
    now = run(1)
    assert now.hotspot and air.hotspot == "wlan0" and "not right" in now.note and len(air.cons) == 1


def test_one_radio_does_both_on_the_same_channel(start):
    def prepare(air):
        air.net("Home", "12345678", channel=36)

    air, keep, run = start(prepare, how="always", **ONE)
    run(6)
    keep.join("Home", "12345678")
    now = run(10)
    assert now.hotspot and now.wifi and air.hotspot == "ap0" and not now.limit and now.radios == 1 and now.can_look
    hot = air.cons["hot-1"]
    assert (hot["band"], hot["channel"], hot["mac"]) == ("a", "36", "BE:27:EB:00:00:00"), "not the address of the first interface"
    assert not air.lost and air.kernel["wlan0"] == "up", "the chip has dropped the Wi-Fi, and it is back at once"
    keep.choose("never")
    run(3)
    assert "ap0" not in air.radios and air.joined
    keep.forget("Home")
    keep.choose("always")
    run(6)
    assert air.hotspot == "wlan0" and (hot["band"], hot["channel"], hot["mac"]) == ("bg", "6", "")


def test_the_hotspot_follows_a_router_to_another_channel(start):
    air, keep, run = start(lambda air: air.net("Home", "12345678", channel=1), how="always", **ONE)
    run(6)
    keep.join("Home", "12345678")
    assert run(10).wifi and air.cons["hot-1"]["channel"] == "1"
    air.nets["Home"].channel = 11
    now = run(20)
    assert now.wifi and now.hotspot and air.hotspot == "ap0" and air.cons["hot-1"]["channel"] == "11"
    before = len([said for said in air.said if "connection up" in said])
    assert run(300).wifi and len([said for said in air.said if "connection up" in said]) == before, "and then it stays"


def test_a_wifi_that_networkmanager_has_given_up_comes_back_beside_the_hotspot(start):
    air, keep, run = start(lambda air: air.net("Home", "12345678", channel=1), how="always", **ONE)
    run(6)
    keep.join("Home", "12345678")
    assert run(10).wifi
    home = air.nets.pop("Home")
    next(con for con in air.cons.values() if con["ssid"] == "Home")["auto"] = False
    pauses = sum("connection down" in said for said in air.said)
    now = run(400)
    assert now.hotspot and not now.wifi and air.hotspot == "ap0"
    assert sum("connection down" in said for said in air.said) == pauses, "it can look without a pause"
    home.channel, air.nets["Home"], air.guests = 11, home, 1
    assert not run(1000).wifi, "somebody is in the hotspot"
    air.guests = 0
    now = run(1000)
    assert now.wifi and now.hotspot and air.hotspot == "ap0" and air.cons["hot-1"]["channel"] == "11"


def test_a_wifi_that_the_chip_cannot_join_again_beside_the_hotspot_is_back_soon(start):
    """Seen on 2026-12-31: the router had ended the link, and every try failed for as long as the hotspot was on."""
    air, keep, run = start(lambda air: air.net("Home", "12345678", channel=36), how="always", **ONE)
    run(6)
    keep.join("Home", "12345678")
    assert run(10).wifi
    next(con for con in air.cons.values() if con["ssid"] == "Home")["auto"] = False
    air.radios["wlan0"].state, air.radios["wlan0"].con = 30, ""
    now = run(60)
    assert now.wifi and now.hotspot and air.hotspot == "ap0"
    air.radios["wlan0"].state, air.radios["wlan0"].con, air.guests = 30, "", 1
    now = run(300)
    assert now.hotspot and not now.wifi, "somebody is in the hotspot, and stays in it"


def test_a_wifi_that_does_not_come_back_leaves_the_hotspot_on(start):
    air, keep, run = start(lambda air: air.net("Home", "12345678", channel=1), how="always", **ONE)
    run(6)
    keep.join("Home", "12345678")
    assert run(10).wifi
    air.nets["Home"].channel, air.nets["Home"].password = 11, "a new password"
    now = run(60)
    assert now.hotspot and not now.wifi and air.hotspot == "wlan0"


@pytest.mark.parametrize("prepare, words", [
    (lambda air: setattr(air, "twins", False), "only do one at a time"),
    (lambda air: setattr(air.nets["Home"], "channel", 100), "Home uses a channel that is closed"),
])
def test_a_radio_that_cannot_do_both_follows_the_last_wish(start, prepare, words):
    def all_of_it(air):
        air.net("Home", "12345678")
        prepare(air)

    air, keep, run = start(all_of_it, how="always", **ONE)
    run(6)
    keep.join("Home", "12345678")
    now = run(10)
    assert now.wifi == "Home" and not now.hotspot and words in now.note and keep.settings.hotspot == "automatic"
    assert run(300).wifi, "and it stays like that"
    keep.choose("always")
    now = run(10)
    assert now.hotspot and not now.wifi and words in now.limit
    assert run(2000).hotspot
    keep.choose("automatic")
    now = run(10)
    assert now.wifi == "Home" and not now.hotspot, "at once, because nobody is in the hotspot"


def test_the_only_radio_looks_for_the_usual_wifi_now_and_then(start):
    def prepare(air):
        air.cons["h"] = {"id": "Home", "ssid": "Home", "mode": "sta", "psk": "12345678", "auto": True, "hidden": False}

    air, _, run = start(prepare, **ONE)
    assert run(60).hotspot
    before = sum("connection down" in said for said in air.said)
    air.guests = 1
    run(1000)
    assert sum("connection down" in said for said in air.said) == before, "not while somebody is in it"
    air.guests = 0
    run(400)
    assert 1 <= sum("connection down" in said for said in air.said) - before <= 3 and air.hotspot
    air.net("Home", "12345678")
    air.deaf = 2
    now = run(1000)
    assert now.wifi == "Home" and not now.hotspot


def test_when_the_radio_of_the_wifi_is_pulled_out_the_built_in_one_does_both_at_once(start):
    def prepare(air):
        air.net("Home", "12345678", channel=36)
        air.cons["h"] = {"id": "Home", "ssid": "Home", "mode": "sta", "psk": "12345678", "auto": True, "hidden": False}

    air, _, run = start(prepare, how="always")
    now = run(60)
    assert air.joined == {"wlan1": "Home"} and air.hotspot == "wlan0" and now.hotspot
    del air.radios["wlan1"]
    (nm.SYSTEM / "wlan1" / "operstate").unlink()
    air.guests = 2          # they come back by themselves
    now = run(30)
    assert air.joined == {"wlan0": "Home"} and air.hotspot == "ap0" and now.wifi == "Home" and now.hotspot


def test_paired_devices_find_the_way_over_bluetooth(start):
    air, keep, run = start()
    assert run(5).bluetooth == ""
    (nm.SYSTEM / nm.BRIDGE).mkdir()
    keep._looked = -1e9
    assert run(3).bluetooth == "192.168.5.1"
    assert json.loads(keep.file.read_text())["bluetooth"] == "http://192.168.5.1"


def test_the_network_over_bluetooth_is_started_again_when_it_is_gone(start, tmp_path, monkeypatch):
    air, _, run = start()
    monkeypatch.setattr(nm, "BLUETOOTH_RADIOS", tmp_path / "bluetooth")

    def tries(seconds):
        air.said.clear()
        run(seconds)
        return sum("pi-bluetooth" in words for words in air.said)

    assert tries(300) == 0, "there is no radio"
    (tmp_path / "bluetooth" / "hci0").mkdir(parents=True)
    assert tries(15) == 0, "NetworkManager is about to do it"
    assert tries(10) == 1 and tries(600) <= 5, "less and less often"
    (nm.SYSTEM / nm.BRIDGE).mkdir()
    assert tries(300) == 0
    (nm.SYSTEM / nm.BRIDGE).rmdir()
    assert tries(25) == 1, "at once when it goes away again"


def test_what_is_known_already_comes_at_once(start):
    air, keep, run = start(home)
    run(4)
    keep._places, seen = [], []
    publish = keep._publish
    keep._publish = lambda **more: (publish(**more), seen.append(([place.ssid for place in keep.now.places], air.now)))
    keep.look()
    air.deaf = 1        # the look itself finds nothing
    keep.step()
    assert seen[0][0] == ["Home; 5:\\"]


def test_somebody_wants_to_look_around(start):
    air, keep, run = start(**ONE)
    now = run(6)
    assert not now.places and not now.can_look
    air.net("New")
    keep.look()
    assert not run(6).places
    keep.look(pause=True)
    assert keep.now.busy == "Looking around"
    now = run(3)
    assert [place.ssid for place in now.places] == ["New"] and now.hotspot


# -- telling others ---------------------------------------------------------------------------------------------
def test_the_file_for_apps(start):
    air, keep, run = start(home)
    run(5)
    assert json.loads(keep.file.read_text()) == {"ssid": "Pi; Home", "password": "hot: pass", "portal_url": "http://192.168.4.1", "ap_enabled": True, "addresses": [], "wifi": "", "bluetooth": ""}
    if os.name == "posix":
        assert keep.file.stat().st_mode & 0o777 == 0o600
    network.REDIRECT.write_text("")
    air.plug()
    keep.join("Home; 5:\\", "correct horse")
    run(80)
    facts = json.loads(keep.file.read_text())
    assert not facts["ap_enabled"] and facts["wifi"] == "Home; 5:\\" and facts["addresses"] == ["http://192.168.1.25", "http://192.168.88.2"]


def test_the_own_hotspot_is_not_in_the_list(start):
    def prepare(air):
        home(air)
        air.net("Pi; Home", "hot: pass", signal=100)

    _, keep, run = start(prepare)
    run(4)
    keep.look()
    assert [place.ssid for place in run(4).places] == ["Home; 5:\\"]


def test_while_nothing_happens_there_is_hardly_any_work(start):
    air, _, run = start()
    run(20)
    before = len(air.said)
    run(300)
    assert sum("nmcli" in said for said in air.said[before:]) <= 3 * (300 / keeper.CALM + 1), "one look is three commands"


def test_networkmanager_comes_later_and_may_go(start, caplog):
    air, keep, run = start()
    air.running = False
    keep.step()
    assert not keep.now.ready
    air.running = True
    air.switch(False)
    assert run(6).hotspot and air.wifi == "enabled"
    air.switch(False)
    assert run(60).hotspot, "somebody has switched Wi-Fi off in between"
    air.running = False
    keep._looked = -1e9
    keep.start()        # the thread goes on
    time.sleep(0.2)
    keep.close()
    threading.Thread.join(keep, 3)
    assert caplog.text.count("not running") == 1


# -- how a phone gets here ------------------------------------------------------------------------------------------
def test_codes_for_phones():
    both = network.Now(ready=True, hotspot=True, ssid="My;Pi", password="a:b", wifi="Home", wifi_address="192.168.1.20")  # noqa: S106 - invented
    (_, wifi, name), (_, address, below) = network.codes(replace(both, wifi="", wifi_address=""))[0]
    assert (wifi, name, address, below) == (r"WIFI:T:WPA;S:My\;Pi;P:a\:b;;", "My;Pi", "http://192.168.4.1", "192.168.4.1")
    found, line = network.codes(both)
    assert [text for _, text, _ in found] == ["http://192.168.1.20:8080", wifi, "http://192.168.4.1"], "the address depends on where the phone is"
    assert found[0][0] == "Phone in Home" and "Home only needs the first code" in line
    assert len(network.codes(replace(both, wifi="", wifi_address="", cable="direct", cable_address="169.254.3.4"))[0]) == 2, "no phone is at a cable to a laptop"
    assert network.address(both) == "192.168.4.1" and network.address(both, "192.168.1.20") == "192.168.1.20:8080" and network.address(both, "192.168.4.1") == "192.168.4.1"
    assert replace(both, cable="on", cable_address="10.0.0.2").lan == ["192.168.1.20:8080", "10.0.0.2:8080"], "phones are in the Wi-Fi"
    modules = network.qr(wifi)
    assert modules.shape[0] == modules.shape[1] >= 21
    network.REDIRECT.write_text("")
    ((heading, address, _),), line = network.codes(network.Now(ready=True, wifi="Home", wifi_address="192.168.1.20"))
    assert (heading, address, line) == ("Open the page", "http://192.168.1.20", "Your phone has to be in the same Wi-Fi: Home")
    assert network.address(network.Now()).endswith(".local:8080")


def test_which_addresses_are_here():
    assert network.is_here("127.0.0.1") and not network.is_here("192.0.2.1")


def test_without_networkmanager_it_looks_once_a_second_and_not_several_times_in_each_frame(monkeypatch):
    looked, clock = [], [100.0]
    monkeypatch.setattr(network, "_own_address", lambda: looked.append(1) or f"10.0.0.{len(looked)}")
    monkeypatch.setattr(network, "time", SimpleNamespace(monotonic=lambda: clock[0]))
    plain = network.Plain()
    assert {plain.now.cable_address for _ in range(9)} == {"10.0.0.1"} and len(looked) == 1
    clock[0] += 1.1
    assert plain.now.cable_address == "10.0.0.2"


def test_without_networkmanager_the_file_of_the_old_scripts_counts(monkeypatch):
    there = ["192.168.4.1"]
    monkeypatch.setattr(network, "is_here", lambda own: own in there)
    network.HOTSPOT.write_text(json.dumps({"ssid": "Old", "password": "12345678", "portal_url": "http://192.168.4.1/", "ap_enabled": True}), encoding="utf-8")
    now = network.Plain().now
    assert (now.ready, now.hotspot, now.ssid, now.portal) == (False, True, "Old", "192.168.4.1")
    there.clear()
    assert not network.Plain().now.hotspot, "the file stays while the hotspot is off"
    there.append("192.168.4.1")
    for wrong in "[]", "{", '{"ssid": "Old"}':
        network.HOTSPOT.write_text(wrong, encoding="utf-8")
        assert not network.Plain().now.hotspot


# -- the installer ---------------------------------------------------------------------------------------------------------
def _profile(tmp_path, card=None, hostapd=None, **environment):
    """Runs the part of network.sh that writes the connection."""
    code = re.search(r"<<'PYTHON'\n(.*?)\nPYTHON\n", SCRIPT.read_text(encoding="utf-8"), re.S)[1]
    for name, text in ("wifi.json", card), ("hostapd.conf", hostapd):
        (tmp_path / name).unlink(missing_ok=True)
        if text is not None:
            (tmp_path / name).write_text(text, encoding="utf-8")
    target = tmp_path / "hot"
    answer = subprocess.run([sys.executable, "-I", "-", str(target), "pi-hotspot", "192.168.4.1", str(tmp_path / "wifi.json"), str(tmp_path / "hostapd.conf")],
                            input=code, capture_output=True, encoding="utf-8", env={**os.environ, **environment}, check=False)
    return answer.returncode, target.read_text(encoding="utf-8") if target.exists() else ""


def test_the_hotspot_keeps_its_name_and_its_password(tmp_path):
    card = json.dumps({"ssid": "MotionStudio", "password": "EXAMPLE234", "ap_enabled": True})
    _, text = _profile(tmp_path, card)
    assert "\nssid=MotionStudio\n" in text and "\npsk=EXAMPLE234\n" in text and "\nmethod=shared\n" in text and "ap-isolation=1" in text
    _, text = _profile(tmp_path, '{"ssid": "Old; Spot\\ 5"', "ssid=Old; Spot\\ 5\nchannel=6\nwpa_passphrase=old pass: 1;2\\3=\n")
    assert "\nssid=Old\\\\; Spot\\\\ 5\n" in text and "\npsk=old pass: 1;2\\\\3=\n" in text, "the escapes that NetworkManager has understood"
    if os.name == "posix":
        assert (tmp_path / "hot").stat().st_mode & 0o777 == 0o600


def test_a_fresh_hotspot(tmp_path):
    _, first = _profile(tmp_path)
    _, second = _profile(tmp_path)
    assert "\nssid=Pi Home\n" in first and re.search(r"\npsk=[A-Z2-9]{10}\n", first)[0] not in second
    _, text = _profile(tmp_path, HOTSPOT_NAME="Studio", HOTSPOT_PASSWORD="my own words")  # noqa: S106 - invented
    assert "\nssid=Studio\n" in text and "\npsk=my own words\n" in text
    (tmp_path / "hot").unlink()
    assert _profile(tmp_path, HOTSPOT_PASSWORD="short") == (1, "")  # noqa: S106 - invented
