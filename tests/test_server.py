"""The page for phones, over real HTTP."""

import http.client
from io import BytesIO
import json
import socket
import time

from PIL import Image
import pytest

from pi_home import apps, network, server
from pi_home.server import Page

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


def test_other_websites_cannot_choose(page):
    assert page.ask("POST", "/api/start", {"id": "studio"}, {"Host": "192.168.4.1", "Origin": "http://evil.example"})[0] == 403
    assert page.ask("POST", "/api/start", b"x" * 5000)[0] == 413 and not page.wanted


def test_a_phone_that_joins_the_wifi_gets_the_page(page, monkeypatch):
    monkeypatch.setattr(network, "address", lambda: "192.168.4.1")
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


def test_codes_for_phones(tmp_path):
    network.HOTSPOT.write_text(json.dumps({"ssid": "My;Pi", "password": "a:b", "portal_url": "http://192.168.4.1", "ap_enabled": True}), encoding="utf-8")
    (_, wifi, name), (_, address, below) = network.codes()
    assert (wifi, name, address, below) == (r"WIFI:T:WPA;S:My\;Pi;P:a\:b;;", "My;Pi", "http://192.168.4.1", "192.168.4.1")
    modules = network.qr(wifi)
    assert modules.shape[0] == modules.shape[1] >= 21
    network.HOTSPOT.write_text("[]", encoding="utf-8")
    assert len(network.codes()) == 1 and network.codes()[0][2].endswith(":8080")
