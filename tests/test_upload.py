"""The page for files, over real HTTP, also with somebody in the same Wi-Fi who means no good."""

import base64
from contextlib import closing, suppress
import http.client
import json
import re
import socket
import threading
import time
from types import SimpleNamespace
import zlib

from nacl.public import Box, PrivateKey, PublicKey
import pytest

from pi_home import files as module, giving, guard, network, seal, share, upload
from pi_home.files import SPARE, Files
from pi_home.upload import Desk

OWN = {"Host": "192.168.4.1:8081", "X-Pi-Home": "1"}
SONG = bytes(range(256)) * 8_000        # 2 MB
SIZE = len(SONG)
WORDS = "ruba mito kesa nolu"


@pytest.fixture()
def desk():
    files = Files()
    files.prepare([])
    desk = Desk(files, door=seal.Door(), net=SimpleNamespace(now=network.Now()), port=0, host="127.0.0.1", home=8080)
    until = time.monotonic() + 3
    while not desk.port and time.monotonic() < until:
        time.sleep(0.01)
    yield desk
    desk.close()


def ask(desk, method, path, data=None, headers=OWN):
    with closing(http.client.HTTPConnection("127.0.0.1", desk.port, timeout=5)) as connection:
        connection.request(method, path, data, headers)
        answer = connection.getresponse()
        return answer.status, answer.read(), answer.headers


class Phone:
    """Does what door.js and files.js do."""

    def __init__(self, desk, code=None):
        own = PrivateKey.generate()
        self.desk, self.count, self.turn = desk, 0, 0
        self.box = Box(own, PublicKey(base64.b64decode(json.loads(ask(desk, "GET", "/api/hello")[1])["key"])))
        if code is None:
            desk.door.show()
            code = desk.door.code
        self.status, content, _ = ask(desk, "POST", "/api/enter", json.dumps({"key": base64.b64encode(bytes(own.public_key)).decode(), "sealed": self.seal({"code": code})}))
        self.session = json.loads(content).get("session")

    def seal(self, value):
        return base64.b64encode(bytes(self.box.encrypt(json.dumps(value).encode()))).decode()

    def do(self, what, **words):
        self.count += 1
        status, content, _ = ask(self.desk, "POST", "/api/do", json.dumps({"session": self.session, "sealed": self.seal({"count": self.count, "do": what, "with": words})}))
        assert status == 200
        return json.loads(self.box.decrypt(base64.b64decode(json.loads(content)["sealed"])))["value"]

    def note(self, number, at, data, turn=None):
        self.turn += 1
        return {**OWN, "X-Pi-Home-Piece": f"{self.session} {self.seal({'id': number, 'at': at, 'turn': turn or self.turn, 'sum': zlib.crc32(data)})}"}

    def piece(self, number, at, data):
        status, content, _ = ask(self.desk, "POST", "/api/piece", data, self.note(number, at, data))
        return status, json.loads(content)

    def begin(self, name="Song.mp3", size=SIZE, folder="Music"):
        return self.do("begin", folder=folder, name=name, size=size, modified=1)["value"]


def songs(desk):
    return {path.name: path.read_bytes() for path in (desk.files.place / "Music").iterdir()}


def knock(desk, data, wait=5.0):
    """Sends something raw. Returns the answer, and how long that has taken."""
    began = time.monotonic()
    with closing(socket.create_connection(("127.0.0.1", desk.port), timeout=wait)) as line:
        answer = b""
        try:
            line.sendall(data)
            while part := line.recv(65_536):
                answer += part
        except (ConnectionError, TimeoutError):
            pass
    return answer, time.monotonic() - began


# -- how it is meant ----------------------------------------------------------------------------
def test_the_page_and_its_parts(desk):
    for path in upload.PAGES:
        code, content, headers = ask(desk, "GET", path)
        assert code == 200 and len(content) > 300 and headers["X-Content-Type-Options"] == "nosniff" and "default-src 'self'" in headers["Content-Security-Policy"]
    html = ask(desk, "GET", "/")[1].decode()
    assert "http" not in html and "<script>" not in html and " style=" not in html
    code, _, headers = ask(desk, "GET", "/home")
    assert code == 302 and headers["Location"] == "http://192.168.4.1:8080/"


def test_no_text_of_others_ever_becomes_a_part_of_the_page():
    """A name such as <img src=x onerror=...> is only text. The browser gets no way to see it differently."""
    code = (upload.WEB / "files.js").read_text(encoding="utf-8") + (upload.WEB / "door.js").read_text(encoding="utf-8")
    for bad in "innerHTML", "outerHTML", "insertAdjacentHTML", "document.write", "eval(", "new Function", "createContextualFragment", "DOMParser", "javascript:":
        assert bad not in code


def test_a_song_comes_in_two_pieces(desk):
    phone = Phone(desk)
    seen = phone.do("files")["value"]
    assert [one["path"] for one in seen["folders"]] == ["Movies", "Music", "Pictures"] and seen["room"] > 0 and seen["share"] is None and not seen["app"]
    start = phone.begin()
    assert phone.piece(start["id"], 0, SONG[:1_500_000]) == (200, {"have": 1_500_000})
    assert phone.piece(start["id"], 1_500_000, SONG[1_500_000:]) == (200, {"have": len(SONG), "done": True, "name": "Song.mp3"})
    assert songs(desk) == {"Song.mp3": SONG} and phone.do("look", folder="Music")["value"]["files"] == [{"name": "Song.mp3", "size": len(SONG)}]
    assert phone.do("check", folder="Music", names=["Song.mp3", "x.pdf"])["value"]["files"] == [{"name": "Song.mp3", "fits": True, "there": True}, {"name": "x.pdf", "fits": False, "there": False}]
    assert phone.do("delete", folder="Music", name="Song.mp3")["value"]["files"] == [] and not songs(desk)
    for what, words in ("nothing", {}), ("share", {"on": True}), ("rest", {}), ("look", {}), ("delete", {}), ("begin", {}), ("check", {"folder": "Music", "names": [5]}):
        assert "error" in phone.do(what, **words)


def test_a_code_in_a_picture_lets_a_phone_in_while_the_display_shows_it(desk, monkeypatch):
    ending = desk.ending()
    code = ending.partition("#")[2]
    assert ending.startswith(f":{desk.port}/#") and len(code) == 16 and desk.ending() == ending, "the picture does not change while people look at it"
    assert Phone(desk, code).do("files")["value"] and Phone(desk, code).do("files")["value"], "for everybody in the room"
    now = time.monotonic()
    monkeypatch.setattr(seal.time, "monotonic", lambda: now + seal.INVITED + 1)
    assert Phone(desk, code).status == 403 and Phone(desk, "").status == 403
    assert desk.ending() != ending


def get(desk, address, method="GET", **more):
    status, content, headers = ask(desk, method, address, headers={**OWN, **{name.replace("_", "-"): value for name, value in more.items()}})
    return status, content, headers


def filled(desk, name="S\u00f6ng & more.mp3", data=SONG):
    (desk.files.place / "Music" / name).write_bytes(data)
    return name


def test_a_file_goes_to_a_phone(desk):
    phone, name = Phone(desk), filled(desk)
    gift = phone.do("get", folder="Music", name=name)["value"]
    assert (gift["name"], gift["size"]) == (name, SIZE) and re.fullmatch(r"/get/[\w-]{20,}", gift["address"])
    assert phone.do("got", ids=[gift["id"], "x"])["value"] == {gift["id"]: {"state": "waits", "have": 0}}
    status, content, headers = get(desk, gift["address"], "HEAD")
    assert status == 200 and not content and headers["Content-Length"] == str(SIZE)
    status, content, headers = get(desk, gift["address"])
    assert status == 200 and content == SONG and headers["Accept-Ranges"] == "bytes" and "Content-Range" not in headers
    assert headers["Content-Disposition"] == "attachment; filename*=UTF-8''S%C3%B6ng%20%26%20more.mp3" and headers["Content-Type"] == "application/octet-stream"
    assert headers["X-Content-Type-Options"] == "nosniff" and "sandbox" in headers["Content-Security-Policy"], "it is never shown as a page"
    until = time.monotonic() + 3
    while (now := phone.do("got", ids=[gift["id"]])["value"][gift["id"]])["state"] != "done" and time.monotonic() < until:
        time.sleep(0.02)
    assert now == {"state": "done", "have": SIZE}


def test_the_address_of_a_file_is_good_once(desk):
    phone, name = Phone(desk), filled(desk)
    address = phone.do("get", folder="Music", name=name)["value"]["address"]
    assert get(desk, address, "HEAD")[0] == 200 and get(desk, address)[1] == SONG
    for method, more in ("GET", {}), ("HEAD", {}), ("GET", {"Range": "bytes=5-"}), ("GET", {"Range": "bytes=0-0"}):
        status, content, _ = get(desk, address, method, **more)
        assert status == 404 and SONG[:20] not in content, "somebody has seen it in the Wi-Fi"


def test_after_a_lost_connection_a_file_goes_on(desk):
    phone, name = Phone(desk), filled(desk)

    def fresh():
        return phone.do("get", folder="Music", name=name)["value"]["address"]
    address = fresh()
    mark = get(desk, address, "HEAD")[2]["ETag"]
    for wanted, begin, end in ("bytes=5-9", 5, 10), ("bytes=1000-", 1000, SIZE), ("bytes=5-99999999", 5, SIZE), ("bytes=0-", 0, SIZE):
        status, content, headers = get(desk, address, Range=wanted, If_Range=mark)
        assert (status, headers["Content-Range"]) == (206, f"bytes {begin}-{end - 1}/{SIZE}") and content == SONG[begin:end]
    for wanted in "bytes=99999999-", "bytes=9-5", "bytes=-5", "bytes=1-2,5-6", "x":
        status, content, headers = get(desk, fresh(), Range=wanted)
        assert status == 200 and content == SONG and "Content-Range" not in headers, wanted
    assert get(desk, fresh(), Range="bytes=5-", If_Range='"another"')[1] == SONG
    address = fresh()
    filled(desk, data=b"another song")
    assert get(desk, address, Range="bytes=5-")[0] == 404, "nobody gets half of the old and half of the new one"


def test_a_browser_gets_several_parts_at_once(desk):
    """Chrome on Android does that with large files."""
    phone, name = Phone(desk), filled(desk)
    gift = phone.do("get", folder="Music", name=name)["value"]

    def now():
        time.sleep(0.05)
        return desk.giving.states([gift["id"]])[gift["id"]]
    third = SIZE // 3
    assert get(desk, gift["address"], Range=f"bytes={2 * third}-")[0] == 206 and now() == {"state": "goes", "have": SIZE - 2 * third}, "the last part is there, and it is not done"
    assert get(desk, gift["address"], Range=f"bytes=0-{third + 9}")[0] == 206 and now() == {"state": "goes", "have": SIZE - third + 10}
    assert get(desk, gift["address"], Range=f"bytes={third}-{2 * third - 1}")[0] == 206 and now() == {"state": "done", "have": SIZE}
    assert get(desk, gift["address"])[0] == 404
    assert giving.joined([[5, 9], [0, 3], [3, 4], [6, 7], [8, 12]]) == [[0, 4], [5, 12]]


def test_a_download_that_nobody_goes_on_with_is_over(desk):
    phone, name = Phone(desk), filled(desk)
    gifts = [phone.do("get", folder="Music", name=name)["value"] for _ in range(2)]
    now = time.monotonic()
    desk.giving.clock = lambda: now
    for gift in gifts:
        assert get(desk, gift["address"], Range="bytes=0-99")[0] == 206
    time.sleep(0.05)
    desk.giving.clock = lambda: now + giving.BACK - 0.5
    assert get(desk, gifts[0]["address"], Range="bytes=100-199")[0] == 206, "the Wi-Fi was gone for a moment"
    desk.giving.clock = lambda: now + giving.BACK + 0.5
    assert get(desk, gifts[1]["address"], Range="bytes=100-")[0] == 404
    assert giving.BACK <= 10 and giving.WAITS <= 120


def test_nobody_gets_a_file_without_the_code(desk):
    good, name = Phone(desk), filled(desk)
    stranger = Phone(desk, "WRONG1")
    wish = {"do": "get", "with": {"folder": "Music", "name": name}}
    for data in wish, {"session": good.session, **wish}, {"session": good.session, "sealed": stranger.seal({"count": 99, **wish})}, {"session": "x", "sealed": good.seal({"count": 99, **wish})}:
        status, content, _ = ask(desk, "POST", "/api/do", json.dumps(data))
        assert status == 403 and b"/get/" not in content
    sealed = json.dumps({"session": good.session, "sealed": good.seal({"count": 50, **wish})})
    assert ask(desk, "POST", "/api/do", sealed)[0] == 200
    assert ask(desk, "POST", "/api/do", sealed)[0] == 403, "somebody has recorded it and sends it again"
    assert len(desk.giving._gifts) == 1


def test_an_address_is_good_for_one_file_and_one_device_and_not_for_ever(desk, monkeypatch):
    phone, name = Phone(desk), filled(desk)
    gifts = [phone.do("get", folder="Music", name=name)["value"] for _ in range(giving.TOGETHER)]
    assert "are on their way already" in phone.do("get", folder="Music", name=name)["error"]
    assert get(desk, gifts[0]["address"] + "x")[0] == 404 and get(desk, "/get/")[0] == 404
    assert desk.giving.find(gifts[0]["id"], "192.168.4.77") is None
    phone.do("stop", ids=[gifts[0]["id"]])
    assert get(desk, gifts[0]["address"])[0] == 404 and phone.do("got", ids=[gifts[0]["id"]])["value"][gifts[0]["id"]]["state"] == "stopped"
    assert get(desk, gifts[1]["address"])[0] == 200
    now = time.monotonic()
    desk.giving.clock = lambda: now + giving.WAITS + 1
    assert get(desk, gifts[2]["address"])[0] == 404 and "address" in phone.do("get", folder="Music", name=name)["value"], "nobody has fetched them, so others may"


def test_somebody_stops_a_large_file_in_the_middle(desk):
    phone, name = Phone(desk), filled(desk, data=SONG * 20)
    gift = phone.do("get", folder="Music", name=name)["value"]
    with closing(socket.create_connection(("127.0.0.1", desk.port), timeout=5)) as line:
        line.sendall(f"GET {gift['address']} HTTP/1.1\r\nHost: 192.168.4.1:8081\r\n\r\n".encode())
        assert line.recv(1000).startswith(b"HTTP/1.0 200")
        time.sleep(0.3)
        now = phone.do("got", ids=[gift["id"]])["value"][gift["id"]]
        assert now["state"] == "goes" and now["have"] < 20 * SIZE, "it waits for the phone, and not in the memory"
        assert phone.do("stop", ids=[gift["id"]])["value"][gift["id"]]["state"] in ("goes", "stopped")
        got = 0
        with suppress(ConnectionError):
            while more := line.recv(1 << 20):
                got += len(more)
        assert got < 20 * SIZE
    assert phone.do("got", ids=[gift["id"]])["value"][gift["id"]]["state"] == "stopped"


@pytest.mark.parametrize(("folder", "name"), [("Music", "nothing.mp3"), ("Music", "../../.pi_home.json"), ("Music", ".hidden"), ("Music", "Album"), ("Music", ""), ("Music", None), ("", "Music"), ("..", "x"), (None, "x"), ("Music", "Album/x.mp3"), ("Music", "\0")])
def test_nothing_else_ever_goes_out(desk, folder, name):
    (desk.files.place / "Music" / "Album").mkdir()
    (desk.files.place / "Music" / "Album" / "x.mp3").write_bytes(b"x")
    (desk.files.place / "Music" / ".hidden").write_bytes(b"x")
    (desk.files.place.parent / ".pi_home.json").write_bytes(b"x")
    assert "error" in Phone(desk).do("get", folder=folder, name=name)


def test_a_new_folder_and_new_names_on_the_page(desk):
    phone = Phone(desk)
    filled(desk, "a.mp3")
    assert phone.do("make", folder="Music", name=" My: Album ")["value"] == {"name": "My_ Album"}
    assert phone.do("rename", folder="Music", name="a.mp3", new="b")["value"] == {"name": "b.mp3"}
    assert "is there already" in phone.do("make", folder="Music", name="b.mp3")["error"]
    assert sorted(songs_and_folders(desk)) == ["My_ Album", "b.mp3"]


def songs_and_folders(desk):
    return [path.name for path in (desk.files.place / "Music").iterdir()]


def test_the_page_says_which_app_is_on(desk):
    desk.files.playing = "Studio"
    assert json.loads(ask(desk, "GET", "/api/hello")[1])["app"] == "Studio" and Phone(desk).do("files")["value"]["app"] == "Studio"


def test_the_port_may_be_taken_for_a_while(monkeypatch):
    monkeypatch.setattr(upload, "RETRY", 0.05)
    with socket.socket() as other:
        other.bind(("127.0.0.1", 0))
        other.listen()
        files = Files()
        files.prepare([])
        desk = Desk(files, door=seal.Door(), port=other.getsockname()[1], host="127.0.0.1")
        time.sleep(0.2)
        assert desk._server is None
    try:
        until = time.monotonic() + 5
        while desk._server is None and time.monotonic() < until:
            time.sleep(0.02)
        assert ask(desk, "GET", "/")[0] == 200
    finally:
        desk.close()


def test_the_share_on_the_page(desk):
    said = []
    desk.share = SimpleNamespace(now=share.Now(there=True, password=WORDS), switch=lambda on, renew=False: said.append((on, renew)))
    phone = Phone(desk)
    assert phone.do("files")["value"]["share"] == {"there": True, "on": False, "busy": "", "note": ""}, "no password while it is off"
    phone.do("share", on=True)
    phone.do("share", on=True, renew=True)
    phone.do("share", on="yes")
    assert said == [(True, False), (True, True), (False, False)]
    desk.share.now = share.Now(there=True, on=True, password=WORDS)
    desk.net.now = network.Now(wifi_address="192.168.1.50")
    seen = phone.do("files")["value"]["share"]
    assert seen["password"] == WORDS and seen["user"] == "files" and seen["near"] == [["\\\\192.168.1.50\\Files", "smb://192.168.1.50/Files"]]


# -- somebody without the code --------------------------------------------------------------------------
def test_nothing_without_the_code(desk):
    phone = Phone(desk, "WRONG1")
    assert phone.status == 403 and phone.session is None
    good = Phone(desk)
    number = good.begin()["id"]
    phone.session = good.session        # it has heard this in the Wi-Fi, but does not know the key
    assert phone.piece(number, 0, b"x")[0] == 403
    for headers in OWN, {**OWN, "X-Pi-Home-Piece": "x"}, {**OWN, "X-Pi-Home-Piece": "a b c"}, {**OWN, "X-Pi-Home-Piece": f"{good.session} AAAA"}, {**OWN, "X-Pi-Home-Piece": f"nobody {good.seal({'id': number})}"}:
        assert ask(desk, "POST", "/api/piece", b"x", headers)[0] == 403
    for data in b"", b"{", b"[]", b'{"session": 5, "sealed": []}', b'{"session": "x", "sealed": "y"}':
        assert ask(desk, "POST", "/api/do", data)[0] == 403
    assert [len(data) for data in songs(desk).values()] == [0]
    desk.door = None
    assert ask(desk, "GET", "/")[0] == 302, "without the package for sealed messages there is no way in"
    assert ask(desk, "GET", "/api/hello")[0] == 404 and phone.piece(number, 0, b"x")[0] == 403


def test_a_note_is_good_for_one_piece(desk):
    phone = Phone(desk)
    number = phone.begin(size=2_000)["id"]
    note = phone.note(number, 0, b"a" * 500)
    assert ask(desk, "POST", "/api/piece", b"a" * 500, note)[0] == 200
    assert ask(desk, "POST", "/api/piece", b"a" * 500, note)[0] == 409, "somebody has recorded it and sends it again"
    note = phone.note(number, 500, b"a" * 500)
    status, content, _ = ask(desk, "POST", "/api/piece", b"b" * 500, note)
    assert status == 409 and b"damaged" in content, "somebody has caught it and sends something else with it"
    for data in {"id": [number]}, {}, [1], "x", 5, None:
        assert ask(desk, "POST", "/api/piece", b"x", {**OWN, "X-Pi-Home-Piece": f"{phone.session} {phone.seal(data)}"})[0] in (403, 409)
    assert list(songs(desk).values()) == [b"a" * 500]


def test_other_websites_cannot_do_anything(desk):
    phone = Phone(desk)
    number = phone.begin()["id"]
    note = phone.note(number, 0, b"x")
    for headers in {**note, "Host": "evil.example"}, {**note, "Host": "evil.example:8081"}, {**note, "Host": ""}, {key: value for key, value in note.items() if key != "X-Pi-Home"}:
        assert ask(desk, "POST", "/api/piece", b"x", headers)[0] == 403
        assert ask(desk, "POST", "/api/code", b"{}", headers)[0] == 403
    code, _, headers = ask(desk, "GET", "/", headers={"Host": "evil.example"})
    assert code == 302 and headers["Location"].startswith("http://127.0.0.1:"), "a phone in the hotspot that asks for any page lands here"
    assert ask(desk, "OPTIONS", "/api/piece")[0] == 501 and ask(desk, "PUT", "/Music/x.mp3", b"x")[0] == 501 and not desk.door.visible


def test_no_file_has_an_address_that_somebody_could_guess(desk):
    """And none is shown as a page, whatever is in it."""
    place = desk.files.place / "Movies"
    (place / "page.html").write_text("<script>alert(1)</script>")
    for path in "/Movies/page.html", "/files/Movies/page.html", "/../Movies/page.html", "/%2e%2e/files.py", "/../upload.py", "/Files/Movies/page.html", "/api/piece", "/files.js/../../upload.py", "/web/files.js":
        code, content, headers = ask(desk, "GET", path)
        assert code == 404 and headers["Content-Type"].startswith("application/json") and b"alert" not in content


# -- somebody who wants to stop it ------------------------------------------------------------------------
def test_a_huge_head_is_not_even_read(desk):
    for data in b"GET / HTTP/1.0\r\n" + b"X-A: " + b"a" * 60_000 + b"\r\n" * 2, b"GET /" + b"a" * 200_000 + b" HTTP/1.0\r\n\r\n", b"GET / HTTP/1.0\r\n" + b"".join(b"X-%d: %s\r\n" % (number, b"b" * 200) for number in range(95)) + b"\r\n", b"\0" * 100_000:
        answer, took = knock(desk, data)
        assert b" 200 " not in answer[:40] and took < 4
    assert ask(desk, "GET", "/")[0] == 200


def test_whoever_is_too_slow_has_to_leave(desk, monkeypatch):
    monkeypatch.setattr(guard, "HEAD_TIME", 0.6)
    began = time.monotonic()
    with closing(socket.create_connection(("127.0.0.1", desk.port), timeout=5)) as line:
        line.settimeout(0.1)
        ended = False
        while not ended and time.monotonic() - began < 5:       # a letter now and then keeps other servers busy for ever
            try:
                line.sendall(b"a")
                ended = line.recv(10) == b""
            except TimeoutError:
                pass
            except ConnectionError:
                ended = True
    assert ended and time.monotonic() - began < 3
    monkeypatch.setattr(guard, "HEAD_TIME", 10.0)
    monkeypatch.setattr(guard, "QUIET", 0.4)
    phone = Phone(desk)
    note = phone.note(phone.begin()["id"], 0, SONG)
    head = "".join(f"{key}: {value}\r\n" for key, value in note.items()).encode()
    answer, took = knock(desk, b"POST /api/piece HTTP/1.0\r\nContent-Length: 1000000\r\n" + head + b"\r\nabc")
    assert took < 4 and b" 409 " in answer[:40] and list(songs(desk).values()) == [b""], "nothing of a broken piece stays"


@pytest.mark.parametrize("length", ["-1", "1e9", "99999999999999", str(upload.PIECE_MOST + 1), "", "x", "+5", "5 5", "٥"])
def test_a_length_that_makes_no_sense(desk, length):
    phone = Phone(desk)
    note = phone.note(phone.begin()["id"], 0, b"x")
    head = "".join(f"{key}: {value}\r\n" for key, value in {**note, "Content-Length": length}.items()).encode()
    answer, _ = knock(desk, b"POST /api/piece HTTP/1.0\r\n" + head + b"\r\nx")
    assert b" 413 " in answer[:40] and list(songs(desk).values()) == [b""]


def test_a_question_that_is_too_long(desk):
    assert ask(desk, "POST", "/api/do", b"x" * 70_000)[0] == 413


def test_one_address_cannot_take_all_connections(desk, monkeypatch):
    monkeypatch.setattr(guard, "EACH", 5)
    lines = [socket.create_connection(("127.0.0.1", desk.port), timeout=5) for _ in range(5)]
    try:
        time.sleep(0.2)
        answer, took = knock(desk, b"GET / HTTP/1.0\r\nHost: 192.168.4.1\r\n\r\n")
        assert answer == b"" and took < 2, "one too many"
        assert sum(thread.name.startswith("Thread-") and "process_request" in thread.name for thread in threading.enumerate()) <= 5
    finally:
        for line in lines:
            line.close()
    until = time.monotonic() + 3
    while desk._server._guests and time.monotonic() < until:
        time.sleep(0.02)
    assert ask(desk, "GET", "/")[0] == 200, "and there is room again once they are gone"


def test_only_so_many_pieces_are_written_at_once(desk):
    phone = Phone(desk)
    number = phone.begin()["id"]
    for _ in range(upload.AT_ONCE):
        assert desk.hands.acquire(blocking=False)
    assert phone.piece(number, 0, SONG)[0] == 409
    desk.hands.release()
    assert phone.piece(number, 0, SONG)[0] == 200


def test_the_disk_cannot_be_filled(desk, monkeypatch):
    phone = Phone(desk)
    number = phone.begin()["id"]
    monkeypatch.setattr(module.shutil, "disk_usage", lambda _: SimpleNamespace(free=SPARE + 1_000))
    status, answer = phone.piece(number, 0, SONG)
    assert status == 409 and "1 GB always stays free" in answer["error"]
    assert "not enough space" in phone.do("begin", folder="Music", name="b.mp3", size=1_001, modified=1)["error"]
    assert list(songs(desk).values()) == [b""]


def test_others_are_served_while_a_file_comes(desk):
    phone = Phone(desk)
    note = phone.note(phone.begin()["id"], 0, SONG)
    head = "".join(f"{key}: {value}\r\n" for key, value in {**note, "Content-Length": len(SONG)}.items()).encode()
    with closing(socket.create_connection(("127.0.0.1", desk.port), timeout=5)) as line:
        line.sendall(b"POST /api/piece HTTP/1.0\r\n" + head + b"\r\n" + SONG[:1_000_000])
        for _ in range(5):
            began = time.monotonic()
            assert ask(desk, "GET", "/")[0] == 200 and time.monotonic() - began < 1
        line.sendall(SONG[1_000_000:])
        assert b" 200 " in line.recv(4_096)[:40]
    assert songs(desk) == {"Song.mp3": SONG}
