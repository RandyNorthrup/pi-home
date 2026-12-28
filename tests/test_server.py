"""The page for phones, over real HTTP."""

import base64
from dataclasses import replace
import http.client
from io import BytesIO
import json
import socket
import time
from types import SimpleNamespace

from nacl.public import Box, PrivateKey, PublicKey
from PIL import Image
import pytest

from pi_home import apps, bluetooth, network, seal, server
from pi_home.bluetooth import Device
from pi_home.nm import Place
from pi_home.server import Page
from pi_home.storage import Hoard, Item, Listing, Storage, Thing
from test_storage import folder_of_people, put, Shop
from test_storing import Fake, GB, MB, WASTE

OWN = {"Host": "192.168.4.1", "X-Pi-Home": "1"}


@pytest.fixture()
def page(install):
    install("Arcade")
    folder = install("Studio", cover="c.png")
    Image.new("RGB", (300, 200), (250, 10, 10)).save(folder / "c.png")
    wanted = []
    page = Page(apps.find(), wanted.append, 0, "127.0.0.1")
    until = time.monotonic() + 3
    while not page.port and time.monotonic() < until:
        time.sleep(0.01)

    def ask(method, path, data=None, headers=OWN):
        connection = http.client.HTTPConnection("127.0.0.1", page.port, timeout=5)
        connection.request(method, path, data if isinstance(data, bytes) or data is None else json.dumps(data), headers)
        answer = connection.getresponse()
        content = answer.read()
        connection.close()
        return answer.status, content, answer.headers

    page.ask, page.wanted = ask, wanted
    Page.seen.clear()
    yield page
    page.close()


def test_the_page_and_its_parts(page):
    for path in server.FILES:
        code, content, headers = page.ask("GET", path)
        assert code == 200 and len(content) > 300 and headers["X-Content-Type-Options"] == "nosniff"
    html = page.ask("GET", "/")[1].decode()
    assert "http" not in html and "<script>" not in html and " style=" not in html
    code, content, _ = page.ask("GET", "/cover/1.jpg")
    picture = Image.open(BytesIO(content))
    assert code == 200 and picture.size[0] == picture.size[1] and picture.getpixel((9, 9))[0] > 200
    assert page.ask("GET", "/cover/0.jpg")[0] == 200, "an app without a picture gets a colored one"
    for path in "/cover/2.jpg", "/cover/x.jpg", "/../main.py", "/main.py", "/api/nothing":
        assert page.ask("GET", path)[0] == 404


def test_choosing_an_app(page):
    listed = json.loads(page.ask("GET", "/api/apps")[1])
    assert [app["name"] for app in listed["apps"]] == ["Arcade", "Studio"] and not listed["starting"]
    for wrong in {"id": "gone"}, {"id": ["studio"]}, {}, [1], b"{", b"":
        assert page.ask("POST", "/api/start", wrong)[0] == 400
    assert not page.wanted
    assert page.ask("POST", "/api/start", {"id": "studio"})[0] == 200 and page.ask("POST", "/api/start", {"id": "arcade"})[0] == 200
    assert [app.id for app in page.wanted] == ["studio"], "the first one counts"
    assert json.loads(page.ask("GET", "/api/apps")[1])["starting"] == "Studio"


def test_the_way_to_the_page_for_files(page):
    assert json.loads(page.ask("GET", "/api/apps")[1])["files"] is False and page.ask("GET", "/files")[0] == 404
    page.desk = SimpleNamespace(port=8081)
    code, _, headers = page.ask("GET", "/files")
    assert code == 302 and headers["Location"] == "http://192.168.4.1:8081/" and json.loads(page.ask("GET", "/api/apps")[1])["files"] is True


def test_the_plain_address_leads_to_the_picture(page):
    page.watch = SimpleNamespace(port=8082, on=True)
    code, _, headers = page.ask("GET", "/")
    assert code == 302 and headers["Location"] == "http://192.168.4.1:8082/" and page.ask("GET", "/?apps")[0] == 200
    assert page.ask("GET", "/", headers={"Host": "evil.example"})[2]["Location"].count("evil") == 0, "and never to where a stranger says"
    page.watch.on = False
    assert page.ask("GET", "/")[0] == 200


def test_nobody_can_keep_the_page_busy(page, monkeypatch):
    monkeypatch.setattr(server.guard, "HEAD_TIME", 0.5)
    began = time.monotonic()
    for data in b"GET / HTTP/1.0\r\nX: ", b"GET / HTTP/1.0\r\nX: " + b"a" * 60_000:
        with socket.create_connection(("127.0.0.1", page.port), timeout=5) as line:
            try:
                line.sendall(data)
                assert b" 200 " not in line.recv(100)
            except ConnectionError:
                pass
    assert time.monotonic() - began < 4 and page.ask("GET", "/")[0] == 200


def test_other_websites_cannot_choose(page):
    assert page.ask("POST", "/api/start", {"id": "studio"}, {"Host": "192.168.4.1", "Origin": "http://evil.example"})[0] == 403
    assert page.ask("POST", "/api/start", b"x" * 5000)[0] == 413 and not page.wanted


@pytest.mark.parametrize(("host", "own"), [
    ("localhost", True), ("raspberrypi", True), ("raspberrypi.local", True), ("my-pi_2.local", True), ("127.0.0.1", True), ("10.1.2.3", True), ("169.254.7.7", True), ("192.168.4.1", True), ("172.16.0.1", True), ("172.31.255.9", True),
    ("", False), (".local", False), ("-.local", False), ("evil.example", False), ("evil.example.local", False), ("raspberrypi.local.evil.example", False), ("caf\u00e9.local", False), ("a b.local", False), ("x\r\ny.local", False), ("evil", False),
    ("8.8.8.8", False), ("172.15.0.1", False), ("172.32.0.1", False), ("192.169.0.1", False), ("192.168.4", False), ("192.168.4.1.", False), ("192.168.4.999", False), ("192.168.4.1.evil.example", False), ("192.168.\u0664.1", False),
])
def test_names_of_a_raspberry_pi_at_home(host, own):
    assert server.is_own(host) is own


def test_a_name_without_an_end_keeps_nobody_waiting():
    began = time.monotonic()
    assert not any(server.is_own(host) for host in ("-" * 60_000, "-" * 60_000 + ".local", "1." * 30_000, "a" * 60_000 + ".loca"))
    assert time.monotonic() - began < 0.5


def test_a_phone_that_joins_the_wifi_gets_the_page(page, monkeypatch):
    monkeypatch.setattr(network, "address", lambda _now, _own: "192.168.4.1")
    for path in sorted(server.PROBES):
        code, _, headers = page.ask("GET", path, headers={"Host": "captive.example.com"})
        assert (code, headers["Location"]) == (302, "http://192.168.4.1/")
    page.ask("GET", "/")
    code, content, _ = page.ask("GET", "/hotspot-detect.html", headers={"Host": "captive.apple.com"})
    assert code == 200 and b"Success" in content, "an iPhone stays connected once it has seen the page"


def test_a_phone_tells_the_time(page, monkeypatch, tmp_path):
    monkeypatch.setattr(network.sys, "platform", "linux")
    monkeypatch.setattr(network, "SYNCED", tmp_path / "missing")
    assert network.clock() is None
    for wrong in "now", 5, 1.8e12, 10 ** 15:
        assert page.ask("POST", "/api/clock", {"now": wrong})[0] == 400
    assert page.ask("POST", "/api/clock", {"now": 1_800_000_000_000})[0] == 200
    assert network.clock() == (8, 0)


def test_it_waits_for_its_port_and_gives_it_back(monkeypatch):
    monkeypatch.setattr(server, "RETRY", 0.05)
    with socket.socket() as other:
        other.bind(("127.0.0.1", 0))
        other.listen()
        port = other.getsockname()[1]
        page = Page([], print, port, "127.0.0.1")
        time.sleep(0.2)
        assert not page.port
    until = time.monotonic() + 3
    while not page.port and time.monotonic() < until:
        time.sleep(0.01)
    assert page.port == port
    page.close()
    with socket.socket() as other:
        other.bind(("127.0.0.1", port))


# -- changing the network -----------------------------------------------------------------------
class Phone:
    """What network.js does."""

    def __init__(self, page):
        self.page, self.count, self.session = page, 0, None
        key = PrivateKey.generate()
        self.public = base64.b64encode(bytes(key.public_key)).decode()
        self.box = Box(key, PublicKey(base64.b64decode(json.loads(page.ask("GET", "/api/hello")[1])["key"])))

    def seal(self, value):
        return base64.b64encode(bytes(self.box.encrypt(json.dumps(value).encode()))).decode()

    def enter(self, code):
        status, content, _ = self.page.ask("POST", "/api/enter", {"key": self.public, "sealed": self.seal({"code": code})})
        self.session = json.loads(content).get("session")
        return status

    def do(self, what, **words):
        self.count += 1
        data = {"session": self.session, "sealed": self.seal({"count": self.count, "do": what, "with": words})}
        status, content, _ = self.page.ask("POST", "/api/do", data)
        if status != 200:
            return status
        answer = json.loads(self.box.decrypt(base64.b64decode(json.loads(content)["sealed"])))
        assert answer["to"] == self.count
        self.sent = data
        return answer["value"]


@pytest.fixture()
def able(page):
    asked = []
    page.net = SimpleNamespace(
        now=network.Now(ready=True, radios=1, hotspot=True, ssid="Pi Home", password="EXAMPLE234", places=(Place("Home", 80, "password"), Place("Bad \udce9", 9, "")), known=frozenset({"Home"})),  # noqa: S106 - invented
        settings=SimpleNamespace(hotspot="automatic"), look=lambda pause: asked.append(("look", pause)), forget=lambda ssid: asked.append(("forget", ssid)),
        choose=lambda how: asked.append(("choose", how)), join=lambda ssid, password, hidden: asked.append(("join", ssid, password, hidden)))
    page.door, page.asked = seal.Door(), asked
    return page


def test_without_the_installer_of_the_network_nobody_can_change_it(page):
    assert json.loads(page.ask("GET", "/api/apps")[1])["network"] is False
    assert page.ask("GET", "/api/hello")[0] == 404
    for path in "/api/code", "/api/enter", "/api/do":
        assert page.ask("POST", path, {})[0] == 404


def test_who_has_seen_the_code_may_change_the_network(able):
    phone = Phone(able)
    assert phone.enter(able.door.code) == 403, "it has to be on the TV"
    assert able.ask("POST", "/api/code", {})[0] == 200 and able.door.visible
    assert phone.enter("AAAAAA") == 403 and phone.do("state") == 403
    phone.count = 0
    assert phone.enter(" " + able.door.code.lower()) == 200 and not able.door.visible
    state = phone.do("state")["value"]
    assert state["name"] == "Pi Home" and state["here"] == "network" and [place["saved"] for place in state["places"]] == [True, False]
    assert "EXAMPLE234" not in json.dumps(state)
    phone.do("join", ssid="Home", password="correct horse", hidden=False)  # noqa: S106 - invented
    assert "correct" not in json.dumps(phone.sent), "sealed"
    phone.do("join", ssid=state["places"][1]["ssid"])
    phone.do("forget", ssid="Home")
    phone.do("hotspot", how="always")
    phone.do("look", pause=True)
    assert able.asked == [("join", "Home", "correct horse", False), ("join", "Bad \udce9", "", False), ("forget", "Home"), ("choose", "always"), ("look", True)]
    assert able.ask("POST", "/api/do", phone.sent)[0] == 403, "nobody can send the same again"


@pytest.mark.parametrize("what, words", [
    ("join", {"ssid": "Home", "password": "short"}), ("join", {"ssid": "x" * 33}), ("join", {"ssid": ""}), ("join", {"ssid": 5}), ("join", {"ssid": "\ud83d"}), ("join", {"ssid": "Home", "password": 12345678}),
    ("hotspot", {"how": "sometimes"}), ("hotspot", {"how": ["always"]}), ("forget", {}), ("reboot", {}), (["join"], {}), (None, {}),
])
def test_nonsense_is_refused(able, what, words):
    able.door.show()
    phone = Phone(able)
    phone.enter(able.door.code)
    assert "error" in phone.do(what, **words) and not able.asked


def test_guessing_the_code(able, monkeypatch):
    able.door.show()
    first, phone = able.door.code, Phone(able)
    for _ in range(seal.TRIES):
        assert phone.enter("AAAAAA") == 403
    assert able.door.code != first and phone.enter(first) == 403
    for wrong in {}, {"key": "x", "sealed": "y"}, {"key": phone.public, "sealed": base64.b64encode(b"x" * 60).decode()}, {"key": [], "sealed": 5}:
        assert able.ask("POST", "/api/enter", wrong)[0] == 403
    assert phone.enter(able.door.code) == 200
    now = time.monotonic()
    monkeypatch.setattr(seal, "time", SimpleNamespace(monotonic=lambda: now + seal.IDLE + 5))
    assert phone.do("state") == 403, "after an hour it needs a new code"


# -- Bluetooth ------------------------------------------------------------------------------------
PAD, KEYS = Device("AA", "Pad", "pad"), Device("BB", "Keyboard", "keyboard", paired=True, connected=True, battery=70)


class Radio:
    """Knows two devices, and remembers what it was asked for."""

    def __init__(self):
        self.asked, self.now = [], bluetooth.Now(there=True, name="Pi", devices=(KEYS, PAD))

    def change(self, **facts):
        self.now = replace(self.now, **facts)

    def pair(self, address):
        self.asked.append(("pair", address))
        self.change(busy="Pairing Pad")

    def __getattr__(self, name):
        if name.startswith("_") or not hasattr(bluetooth.Bluetooth, name):
            raise AttributeError(name)
        return lambda *words: self.asked.append((name, *words))


@pytest.fixture()
def near(page):
    """A page of somebody who knows the code, where there is only Bluetooth."""
    page.radio, page.door = Radio(), seal.Door()
    page.door.show()
    phone = Phone(page)
    phone.enter(page.door.code)
    phone.radio = page.radio
    return phone


def test_bluetooth_on_a_phone(page, near):
    state = json.loads(page.ask("GET", "/api/apps")[1])
    assert state["bluetooth"] and not state["network"] and not state["store"]
    state = near.do("devices")["value"]
    assert state["devices"] == [
        {"id": "BB", "name": "Keyboard", "kind": "Keyboard", "paired": True, "connected": True, "battery": 70, "other": False},
        {"id": "AA", "name": "Pad", "kind": "Controller", "paired": False, "connected": False, "battery": None, "other": False}]
    near.do("disconnect", id="BB")
    near.do("connect", id="BB")
    near.do("unpair", id="BB")
    near.do("cancel")
    assert near.radio.asked == [("disconnect", "BB"), ("connect", "BB"), ("forget", "BB"), ("cancel",)]


def test_it_only_searches_while_a_page_says_that_somebody_looks(near):
    near.do("devices")
    near.do("devices", find="yes")
    near.do("devices", find=False)
    assert not near.radio.asked, "an open page alone does not search: Wi-Fi and Bluetooth share an antenna"
    near.do("devices", find=True)
    assert near.radio.asked == [("look",)]


def test_headphones_on_a_phone(page, near):
    played, box = [], Device("EE", "Evening Star", "sound", paired=True, connected=True)
    near.radio.change(devices=(box, KEYS), quiet=True)
    assert "error" in near.do("test", id="EE"), "there is no PipeWire"
    page.sound = SimpleNamespace(near=lambda: {"EE": "bluez_output.EE.1"}, test=played.append)
    assert near.do("test", id="EE")["value"]["quiet"] and played == ["bluez_output.EE.1"] and not near.radio.asked
    assert "error" in near.do("test", id="BB") and "error" in near.do("test") and len(played) == 1
    near.do("devices", find=True, seek=True)
    assert near.radio.asked == [("seek",), ("look",)], "somebody wants to pair a controller as well"


def test_pairing_with_a_phone(near):
    assert near.do("pair", id="AA", find=False)["value"]["busy"] == "Pairing Pad"
    near.do("devices")
    assert near.radio.asked == [("pair", "AA"), ("look",), ("look",)], "somebody has to be there for the questions of BlueZ"
    for what in "pair", "connect", "disconnect", "unpair":
        assert "one thing at a time" in near.do(what, id="AA" if what == "pair" else "BB")["error"]
    near.radio.change(question="012345")
    assert near.do("devices")["value"]["question"] == "012345"
    for wrong in {}, {"code": "999999", "yes": True}:
        assert "error" in near.do("answer", **wrong)
    near.radio.asked.clear()
    near.do("answer", code="012345", yes=True)
    near.do("answer", code="012345", yes="yes")
    assert [asked for asked in near.radio.asked if asked[0] == "answer"] == [("answer", True), ("answer", False)]
    near.radio.change(question="", typing="4711", busy="", note="Pad is paired.")
    state = near.do("devices")["value"]
    assert (state["typing"], state["note"], state["good"]) == ("4711", "Pad is paired.", True)


@pytest.mark.parametrize("what, words", [
    ("pair", {}), ("pair", {"id": "CC"}), ("pair", {"id": ["AA"]}), ("pair", {"id": "BB"}), ("connect", {"id": "AA"}), ("disconnect", {"id": "AA"}), ("unpair", {"id": "AA"}), ("unpair", {"id": 5}),
    ("answer", {"code": "", "yes": True}), ("show", {}), ("forget", {"id": "BB"}), ("state", {}), ("get", {"ids": ["arcade"]}),
])
def test_what_bluetooth_refuses(near, what, words):
    assert "error" in near.do(what, **words) and not near.radio.asked


def test_bluetooth_needs_the_code(page, near):
    stranger = Phone(page)
    for what in server.NEAR:
        assert stranger.do(what, id="AA", find=True) == 403
        assert page.ask("POST", "/api/do", {"do": what, "with": {"id": "AA", "find": True}})[0] == 403
        assert page.ask("POST", "/api/do", {"session": near.session, "do": what, "with": {"id": "AA"}})[0] == 403, "a session alone is not enough: the message has to be sealed"
        assert page.ask("POST", f"/api/{what}", {"id": "AA"})[0] == 400 and page.ask("GET", f"/api/{what}")[0] == 404
    near.do("devices")
    headers = {"Host": "192.168.4.1", "Origin": "http://evil.example"}
    near.count += 1
    message = {"session": near.session, "sealed": near.seal({"count": near.count, "do": "pair", "with": {"id": "AA"}})}
    assert page.ask("POST", "/api/do", message, headers)[0] == 403, "another website cannot do it either"
    assert not near.radio.asked and page.ask("POST", "/api/do", message)[0] == 200
    assert page.ask("POST", "/api/do", message)[0] == 403 and near.radio.asked == [("pair", "AA"), ("look",)], "nobody can send the same again"


def test_without_bluetooth_there_is_no_page_for_it(page, able):
    assert json.loads(page.ask("GET", "/api/apps")[1])["bluetooth"] is False
    able.door.show()
    phone = Phone(able)
    phone.enter(able.door.code)
    assert "no Bluetooth" in phone.do("devices")["error"]


# -- the store ------------------------------------------------------------------------------------
@pytest.fixture()
def shop(page, tmp_path):
    from pi_home import store
    asked = []
    offers = tuple(store.Offer(number, name, "https://github.com/x/y", "2.0.0", "2" * 40, 5, 7, "About", "More", "A webcam") for number, name in (("arcade", "Arcade"), ("new", "New"), ("pi-home", "Pi Home")))
    mine = {number: store.Mine(number, name, tmp_path, kind, "1" * 40, 1, version, data)
            for number, name, kind, version, data in (("arcade", "Arcade", "store", "1.0.0", (".arcade",)), ("studio", "Studio", "own", "", ()), ("pi-home", "Pi Home", "store", "1.0.0", ()))}
    (tmp_path / "home" / ".arcade").write_bytes(b"x" * 50)
    page.store = SimpleNamespace(
        now=store.Now(offers, mine, ("arcade", "pi-home"), last="It went well."), asked=asked, holds=lambda number: number in page.store.now.waiting,
        look=lambda now: asked.append(("look", now)), get=lambda *numbers: asked.append(("get", *numbers)), remove=lambda number, data, packages: asked.append(("remove", number, data, packages)),
        weigh=lambda number, going=False: asked.append(("weigh", number, going)))
    page.storage = Fake(Thing("app", "arcade", "Arcade", 90, data=40, cache=10))
    page.door = seal.Door()
    store.CACHE.mkdir()
    store.cover_file(offers[1]).write_bytes(b"picture")
    page.door.show()
    phone = Phone(page)
    phone.enter(page.door.code)
    phone.asked = asked
    return phone


def test_the_store_on_a_phone(page, shop):
    state = json.loads(page.ask("GET", "/api/apps")[1])
    assert state["store"] and not state["network"]
    state = shop.do("shop")["value"]
    found = {app["id"]: app for app in state["apps"]}
    assert [app["state"] for app in state["apps"]] == ["update", "get", "update", "own"] and state["last"] == "It went well."
    assert found["arcade"]["here"] == "1.0.0" and "~/.arcade" == found["arcade"]["places"] and "gone for good" in found["studio"]["losses"] and found["arcade"]["data"] == 50 and found["new"]["needs"] == "A webcam" and found["pi-home"]["home"] and not found["studio"]["offered"]
    shop.do("get", ids=["pi-home", "new", "arcade"])
    shop.do("remove", id="arcade", data=True)
    shop.do("remove", id="studio")
    shop.do("check")
    assert shop.asked == [("look", False), ("get", *shop.asked[1][1:]), ("remove", "arcade", True, False), ("remove", "studio", False, False), ("look", True)]
    assert shop.asked[1][-1] == "pi-home" and set(shop.asked[1]) == {"get", "new", "arcade", "pi-home"}
    assert page.ask("GET", "/store/new.jpg")[1] == b"picture"
    for path in "/store/arcade.jpg", "/store/none.jpg", "/store/..%2f..%2fx.jpg", "/store/../x.jpg":
        assert page.ask("GET", path)[0] == 404


def test_the_store_on_a_phone_tells_how_much_room_it_takes(page, shop):
    from pi_home import store
    page.store.now = replace(page.store.now, costs={"new": store.Cost(24 * MB, 60 * MB, 90 * MB), "arcade": store.Cost(3 * MB, 1 * MB, 20 * MB, lacking=230 * MB, update=True)}, lacking=230 * MB, goes={"arcade": (("kodi", "libkodi"), 80 * MB)})
    state = shop.do("shop", id="new")["value"]
    found = {app["id"]: app for app in state["apps"]}
    assert "24 MB" in found["new"]["cost"] and "60 MB" in found["new"]["cost"] and not found["new"]["lacking"]
    assert "230 MB" in found["arcade"]["cost"] and found["arcade"]["lacking"] == state["lacking"] == 230 * MB and "cost" not in found["studio"]
    assert "80 MB: kodi and libkodi" in found["arcade"]["goes"] and not found["studio"]["goes"]
    shop.do("shop", id="arcade", going=True)
    shop.do("shop", id=["arcade"], going=True)
    shop.do("remove", id="arcade", packages=True)
    assert [asked for asked in shop.asked if asked[0] != "look"] == [("weigh", "new", False), ("weigh", "arcade", True), ("remove", "arcade", False, True)], "packages only go when somebody has read that they do"


@pytest.mark.parametrize("what, words", [
    ("get", {}), ("get", {"ids": []}), ("get", {"ids": ["none"]}), ("get", {"ids": [5]}), ("get", {"ids": "new"}), ("remove", {"id": "pi-home"}), ("remove", {"id": "new"}), ("remove", {"id": ["arcade"]}),
    ("state", {}), ("join", {"ssid": "Home"}),
])
def test_what_the_store_refuses(page, shop, what, words):
    assert "error" in shop.do(what, **words) and not shop.asked


def test_the_store_needs_the_code(page, shop):
    stranger = Phone(page)
    assert stranger.enter("AAAAAA") == 403 and stranger.do("remove", id="arcade") == 403 and not shop.asked


def test_an_app_that_is_being_updated_does_not_start(page, shop):
    page.store.now = replace(page.store.now, waiting=("arcade",))
    assert page.ask("POST", "/api/start", {"id": "arcade"})[0] == 400 and page.ask("POST", "/api/start", {"id": "studio"})[0] == 200
    assert not page.wanted[1:] and page.wanted[0].id == "studio"


def test_a_phone_in_the_hotspot_is_told_so(able):
    assert able._state("192.168.4.17")["here"] == "hotspot" and able._state("192.168.1.17")["here"] == "network"


# -- the storage ----------------------------------------------------------------------------------
@pytest.fixture()
def tidy(page):
    """A page of somebody who knows the code, where there is only the storage."""
    listing = Listing("Games", (Item("Old", 9 * MB, 7, True, "AAAAAAAA"), Item("big.nes", 5 * MB, 1, False, "BBBBBB-_")), 14 * MB, 5)
    page.storage, page.door = Fake(
        Thing("app", "arcade", "Arcade", 90 * MB, code=74 * MB, data=16 * MB, cache=44 * MB), Thing("folder", "Games", "Games", 14 * MB, 8), waste=WASTE, listings={"Games": listing}), seal.Door()
    page.door.show()
    phone = Phone(page)
    phone.enter(page.door.code)
    phone.asked = page.storage.asked
    return phone


def test_the_storage_on_a_phone(page, tidy):
    state = json.loads(page.ask("GET", "/api/apps")[1])
    assert state["storage"] and not state["store"] and not state["room"]
    state = tidy.do("storage")["value"]
    assert (state["total"], state["free"], state["folder"]) == (117 * GB, 95 * GB, None) and sum(state["parts"]) == 117 * GB
    assert state["things"][0] == {"kind": "app", "id": "arcade", "name": "Arcade", "size": 134 * MB, "files": 0, "code": 74 * MB, "data": 16 * MB, "cache": 44 * MB, "costly": []}
    assert [waste["can"] for waste in state["waste"]] == [False, True, False] and state["spare"] == 44 * MB and "install.sh" in state["missing"], "what needs the installer is there, but not promised"
    tidy.do("clean")
    tidy.do("clear", id="arcade")
    assert [asked for asked in tidy.asked if asked[0] != "seen"] == [("clean",), ("clear", "arcade")]
    page.storage.change(line="Only 900 MB free")
    assert json.loads(page.ask("GET", "/api/apps")[1])["room"] == "Only 900 MB free"


def test_what_took_a_night_on_a_phone(page, tidy):
    hoard = Hoard(".cache/arcade/moments", "Pictures of games", "Games show drawn covers.", 60 * MB)
    page.storage.change(things=(Thing("app", "arcade", "Arcade", 90 * MB, costly=(hoard,)),))
    assert tidy.do("storage")["value"]["things"][0]["costly"] == [{"path": hoard.path, "title": hoard.title, "loss": hoard.loss, "size": 60 * MB}]
    for words in {}, {"id": "arcade"}, {"id": "arcade", "path": ".cache/arcade"}, {"id": "none", "path": hoard.path}, {"path": hoard.path}, {"id": "arcade", "path": 5}:
        assert "error" in tidy.do("drop", **words)
    assert not [asked for asked in tidy.asked if asked[0] == "drop"]
    tidy.do("drop", id="arcade", path=hoard.path)
    assert ("drop", "arcade", hoard.path) in tidy.asked and not [asked for asked in tidy.asked if asked[0] == "open"]


def test_a_folder_on_a_phone(tidy):
    folder = tidy.do("storage", path="Games")["value"]["folder"]
    assert [item["label"] for item in folder["items"]] == ["Old", "big.nes"] and folder["more"] == 3
    assert ("open", "Games") not in tidy.asked, "it is known already"
    tidy.do("storage", path="Games", new=True)
    tidy.do("storage", path="Movies")
    tidy.do("erase", path="Games", marks="AAAAAAAABBBBBB-_")
    assert [asked for asked in tidy.asked if asked[0] in ("open", "erase")] == [("open", "Games"), ("open", "Movies"), ("erase", "Games", ["AAAAAAAA", "BBBBBB-_"])]
    everything = "".join(f"{number:08}" for number in range(200))
    tidy.do("erase", path="Games/" + "x" * 90, marks=everything)
    assert [len(asked[2]) for asked in tidy.asked if asked[0] == "erase"] == [2, 200], "everything that is in a list fits into one message"


@pytest.mark.parametrize("what, words", [
    ("clear", {}), ("clear", {"id": "none"}), ("clear", {"id": ["arcade"]}), ("clear", {"id": "Games"}), ("erase", {}), ("erase", {"path": "Games"}), ("erase", {"path": "Games", "marks": ""}), ("erase", {"path": "Games", "marks": "AAAA"}),
    ("erase", {"path": "Games", "marks": ["AAAAAAAA"]}), ("erase", {"path": 5, "marks": "AAAAAAAA"}), ("erase", {"path": "Games", "marks": "../../.."}), ("erase", {"path": "x" * 1000, "marks": "AAAAAAAA"}), ("remove", {"id": "arcade"}), ("get", {"ids": ["arcade"]}),
])
def test_what_the_storage_refuses(tidy, what, words):
    assert "error" in tidy.do(what, **words) and not tidy.asked


def test_the_storage_needs_the_code(page, tidy):
    stranger = Phone(page)
    for what in "storage", "clean", "clear", "drop", "erase":
        assert stranger.do(what, id="arcade", path="Games", marks="AAAAAAAA") == 403
        assert page.ask("POST", "/api/do", {"do": what, "with": {"id": "arcade"}})[0] == 403
        assert page.ask("POST", f"/api/{what}", {"id": "arcade"})[0] == 400
    assert not tidy.asked


def test_a_phone_deletes_real_files_and_nothing_else(page, tidy, tmp_path):
    home = tmp_path / "home"
    files = home / "Files" / "Games"
    for name in "big.nes", "small.nes", "Many/one.nes":
        put(files / name)
    save = put(home / ".config" / "arcade" / "save")
    page.storage = pi = Storage(Shop(tmp_path), folder_of_people())
    pi.begin()

    def work():
        while pi._orders:
            pi.step()
    tidy.do("storage", path="Games")
    work()
    folder = tidy.do("storage", path="Games")["value"]["folder"]
    marks = {item["name"]: item["mark"] for item in folder["items"]}
    for path in "..", "Games/..", "../.config", "/", "":
        tidy.do("erase", path=path, marks=marks["big.nes"])
        work()
        assert not pi.now.good and pi.now.note
    assert (files / "big.nes").exists() and save.exists()
    (files / "small.nes").write_bytes(b"another one that has come in the meantime")
    tidy.do("erase", path="Games", marks=marks["big.nes"] + marks["small.nes"])
    work()
    assert not (files / "big.nes").exists() and (files / "small.nes").exists() and (files / "Many" / "one.nes").exists(), "only what somebody has seen"


def test_the_sound_on_a_phone(page, tidy):
    asked = []
    state = json.loads(page.ask("GET", "/api/apps")[1])
    assert not state["sound"] and "error" in tidy.do("sound"), "there is none"
    page.sound = SimpleNamespace(there=True, page=lambda words: asked.append(words) or {"level": 40})
    assert json.loads(page.ask("GET", "/api/apps")[1])["sound"] and tidy.do("sound", output="x") == {"value": {"level": 40}} and asked == [{"output": "x"}]
    assert Phone(page).do("sound", output="y") == 403 and len(asked) == 1, "only with the code"


def test_without_the_storage_there_is_no_page_for_it(page, shop):
    page.storage = None
    assert json.loads(page.ask("GET", "/api/apps")[1])["storage"] is False and "error" in shop.do("clean")
    assert {app["id"]: app for app in shop.do("shop")["value"]["apps"]}["arcade"]["data"] == 0
