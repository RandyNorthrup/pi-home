"""The page that shows the display, over real HTTP, with a stand-in for the video."""

import base64
from contextlib import closing
import http.client
import json
from pathlib import Path
import socket
import sys
import time
from types import SimpleNamespace

from nacl.public import Box, PrivateKey, PublicKey
import pytest

from pi_home import hands, seal, watch as module
from pi_home.phones import Phones
from pi_home.settings import Settings
from pi_home.watch import Watch

OWN = {"Host": "192.168.4.1:8082", "X-Pi-Home": "1"}
FACTS = b'{"codecs": "avc1.42C028", "width": 1280, "height": 720}\n'


class Hands:
    there = True

    def __init__(self):
        self.held = []

    def drop(self, who):
        self.dropped = who

    def hold(self, who, words, sticks):
        self.held.append((words, sticks))
        self.last = who
        return True

    def player(self, who):
        return 1

    def keys(self, who, names):
        self.held.append(names)
        return True

    def point(self, x, y, buttons, wheel):
        self.held.append((x, y, buttons, wheel))
        return True

    def write(self, text):
        self.held.append(text)
        return True

    def touch(self, who, fingers):
        self.held.append(fingers)
        return True

    def close(self):
        pass


@pytest.fixture()
def watch(tmp_path, monkeypatch):
    """``watch.lines``: the ends of the service that makes the video, one for each who looks."""
    here = tmp_path / "eye.sock"
    here.touch()
    lines = []

    def eye(self):
        mine, theirs = socket.socketpair()
        theirs.sendall(FACTS + b"BEGIN")
        lines.append(theirs)
        return mine

    monkeypatch.setattr(Watch, "eye", eye)
    watch = Watch(Settings(tmp_path / "settings.json"), seal.Door(), phones=Phones(tmp_path / "phones.json"), hands=Hands(), eye=here, port=0, host="127.0.0.1")
    until = time.monotonic() + 3
    while not watch.port and time.monotonic() < until:
        time.sleep(0.01)
    watch.lines = lines
    yield watch
    watch.close()
    for line in lines:
        line.close()


def ask(watch, method, path, data=None, headers=OWN):
    with closing(http.client.HTTPConnection("127.0.0.1", watch.port, timeout=5)) as connection:
        connection.request(method, path, data, headers)
        answer = connection.getresponse()
        return answer.status, answer.read(), answer.headers


class Phone:
    """Does what door.js and watch.js do."""

    def __init__(self, watch):
        self.watch, self.own, self.count = watch, PrivateKey.generate(), 0
        self.key = base64.b64encode(bytes(self.own.public_key)).decode()

    @property
    def box(self):
        return Box(self.own, PublicKey(base64.b64decode(json.loads(ask(self.watch, "GET", "/api/hello")[1])["key"])))

    def seal(self, value):
        return base64.b64encode(bytes(self.box.encrypt(json.dumps(value).encode()))).decode()

    def _come(self, path, value):
        status, content, _ = ask(self.watch, "POST", path, json.dumps({"key": self.key, "sealed": self.seal(value)}))
        self.session, self.count = json.loads(content).get("session"), 0
        return status

    def enter(self):
        self.watch.door.show()
        assert self._come("/api/enter", {"code": self.watch.door.code}) == 200
        return self

    def back(self):
        return self._come("/api/return", {"again": True})

    def ask(self, **words):
        """Asks for a yes from somebody with a controller. If there is one, this phone is in."""
        status, content, _ = ask(self.watch, "POST", "/api/ask", json.dumps({"key": self.key, **words}))
        found = json.loads(content)
        if "session" in found:
            self.session, self.count = found["session"], 0
        return found if status == 200 else status

    def do(self, what, **words):
        self.count += 1
        status, content, _ = ask(self.watch, "POST", "/api/do", json.dumps({"session": self.session, "sealed": self.seal({"count": self.count, "do": what, "with": words})}))
        if status != 200:
            return status
        answer = json.loads(self.box.decrypt(base64.b64decode(json.loads(content)["sealed"])))["value"]
        return answer.get("value", answer)


def look(watch, words):
    """The connection, and the answer once the video has begun."""
    connection = http.client.HTTPConnection("127.0.0.1", watch.port, timeout=5)
    connection.request("GET", f"/live.mp4?{words}", headers=OWN)
    return connection, connection.getresponse()


def wait(what):
    until = time.monotonic() + 3
    while not what():
        assert time.monotonic() < until
        time.sleep(0.01)


def test_the_page_and_its_parts(watch):
    for path in module.PAGES:
        code, content, headers = ask(watch, "GET", path)
        assert code == 200 and len(content) > 300 and headers["X-Content-Type-Options"] == "nosniff"
    assert "blob:" in ask(watch, "GET", "/")[2]["Content-Security-Policy"], "the player of a browser needs that"
    assert ask(watch, "GET", "/api/apps")[0] == ask(watch, "GET", "/watch.py")[0] == 404
    code, _, headers = ask(watch, "GET", "/", headers={"Host": "evil.example"})
    assert code == 302 and "evil" not in headers["Location"]


def test_somebody_with_the_code_sees_the_display(watch):
    ticket = Phone(watch).enter().do("look")["ticket"]
    connection, answer = look(watch, f"ticket={ticket}")
    with closing(connection):
        assert answer.status == 200 and answer.headers["Content-Type"] == 'video/mp4; codecs="avc1.42C028"'
        assert answer.read(5) == b"BEGIN"
        watch.lines[0].sendall(b"PICTURE")
        assert answer.read(7) == b"PICTURE" and watch.watching == 1
        assert ask(watch, "GET", f"/live.mp4?ticket={ticket}")[0] == 403, "an address is good for once"
        watch.lines[0].close()
        assert answer.read() == b""
    wait(lambda: not watch.watching)


def test_nobody_sees_it_without_the_code(watch):
    for words in "", "ticket=", "ticket=abc", "key=", "key=abc", "key=%00":
        assert ask(watch, "GET", f"/live.mp4?{words}")[0] == 403
    assert Phone(watch)._come("/api/enter", {"code": watch.door.code}) == 403, "the display has not shown one"
    assert Phone(watch).back() == 403
    assert ask(watch, "POST", "/api/do", json.dumps({"session": "x", "sealed": "y"}))[0] == 403
    assert ask(watch, "POST", "/api/code", "{}", {"Host": "192.168.4.1"})[0] == 403, "another website cannot ask"
    assert ask(watch, "POST", "/api/code", "{}", {**OWN, "Host": "evil.example"})[0] == 403
    assert not watch.lines, "and the service has not even been started"


def test_a_phone_is_remembered_if_it_wants_that(watch):
    phone = Phone(watch).enter()
    assert phone.do("look")["known"] is False and phone.do("keep", name="iPhone\n") is True
    assert watch.phones.names == ("iPhone",)
    watch.door = seal.Door()        # Pi Home has started again
    assert phone.do("look") == 403 and phone.back() == 200
    assert phone.do("look")["known"] is True
    assert phone.do("forget") is True and phone.back() == 403


def test_the_switch_ends_it_for_everybody(watch):
    phone = Phone(watch).enter()
    connection, answer = look(watch, f"ticket={phone.do('look')['ticket']}")
    with closing(connection):
        assert answer.read(5) == b"BEGIN"
        watch.settings.watch = "off"
        watch.lines[0].sendall(b"SECRET")
        assert len(answer.read()) <= 6, "what was on its way may still arrive"
    assert "error" in phone.do("look") and "error" in phone.do("hold", down=["a"])
    assert ask(watch, "GET", f"/live.mp4?key={watch.phones.link('K')}")[0] == 403
    assert json.loads(ask(watch, "GET", "/api/hello")[1])["on"] is False


def test_programs_have_an_address_of_their_own(watch):
    link = Phone(watch).enter().do("link")
    connection, answer = look(watch, f"key={link}")
    with closing(connection):
        assert answer.read(5) == b"BEGIN"
    watch.phones.forget()
    assert ask(watch, "GET", f"/live.mp4?key={link}")[0] == 403


def test_the_page_presses_buttons(watch):
    phone = Phone(watch).enter()
    assert phone.do("hold", down=["a", "left"]) == 1 and phone.do("hold", down=[]) == 1
    assert phone.do("hold", down=[], sticks={"left": [0.5, -1]}) == 1
    assert watch.hands.held == [(["a", "left"], {}), ([], {}), ([], {"left": [0.5, -1]})] and watch.hands.last == phone.key, "every phone is a player of its own"
    assert all("error" in phone.do("hold", down=down) for down in ("a", [1])) and "error" in phone.do("nonsense")
    assert all("error" in phone.do("hold", down=[], sticks=sticks) for sticks in ([], {"nose": [0, 0]}, {"left": [0]}, {"left": [2, 0]}, {"left": ["1", 0]}, {"left": [True, 0]}))


def test_the_page_touches_the_display(watch):
    phone = Phone(watch).enter()
    assert phone.do("hold", fingers={"17": [0.5, 1]}) is True and watch.hands.held == [{"17": [0.5, 1]}], "and that alone makes no controller"
    assert all("error" in phone.do("hold", fingers=fingers) for fingers in ([], {"x": [0, 0]}, {"1": [-0.1, 0]}, {"1": [0]}, {str(number): [0, 0] for number in range(11)}))


def test_without_a_display_a_phone_needs_no_code(watch):
    def hello():
        return json.loads(ask(watch, "GET", "/api/hello")[1])

    assert hello()["free"] is False and json.loads(ask(watch, "POST", "/api/code", "{}")[1]) == {"code": ""} and watch.door.visible
    watch.door.hide()
    watch.door.free = lambda address: address == "127.0.0.1"
    code = json.loads(ask(watch, "POST", "/api/code", "{}")[1])["code"]
    assert hello()["free"] is True and Phone(watch)._come("/api/enter", {"code": code}) == 200 and not watch.door.visible


def test_who_is_in_lets_another_one_in(watch):
    code = Phone(watch).enter().do("invite")
    assert watch.door.visible and code == watch.door.code and Phone(watch)._come("/api/enter", {"code": code}) == 200


def test_a_picture_on_the_display_lets_a_phone_in(watch):
    port, _, code = watch.ending().partition("/#")
    assert port == f":{watch.port}" and Phone(watch)._come("/api/enter", {"code": code}) == 200


def test_somebody_with_a_controller_lets_a_phone_in(watch, caplog):
    caplog.set_level("INFO")
    phone = Phone(watch)
    assert phone.ask()["left"] == 60 and watch.door.visible, "the display shows the code as well"
    assert watch.asking.agree()
    assert "session" in phone.ask() and not watch.door.visible
    assert phone.do("look", name="Name")["ticket"] and not watch.asking.agree(), "a yes is for one phone, and the asking ends with it"
    assert json.loads(ask(watch, "GET", "/api/hello")[1])["came"] == 1
    said = " ".join(line.getMessage() for line in caplog.records)
    assert "let a phone in with a controller" in said and "Name" not in said and "127.0.0.1" not in said and phone.key not in said


def test_a_yes_is_worth_nothing_for_somebody_else(watch):
    phone, thief = Phone(watch), Phone(watch)
    phone.ask()
    watch.asking.agree()
    assert "session" not in thief.ask()
    session = json.loads(ask(watch, "POST", "/api/ask", json.dumps({"key": phone.key}))[1])["session"]      # somebody has heard the key of the phone, and is quicker
    thief.session = session
    assert thief.do("look") == 403, "without the other half of the key"
    assert all(ask(watch, "POST", "/api/ask", json.dumps({"key": key}))[0] == 403 for key in (None, "", "A" * 44, 7))
    assert ask(watch, "POST", "/api/ask", json.dumps({"key": phone.key}), {"Host": "192.168.4.1:8082"})[0] == 403, "another website cannot ask"


def test_who_is_in_hears_of_new_ones_and_can_put_them_out(watch):
    old, new = Phone(watch).enter(), Phone(watch)
    old.do("look", name="Old")
    new.ask()
    watch.asking.agree()
    new.ask()
    ticket, link = new.do("look", name="New")["ticket"], new.do("link")
    new.do("keep", name="New")
    news = old.do("new")
    assert [one["name"] for one in news] == ["New"] and new.do("new") == []
    assert "error" in new.do("out", id=1) and old.do("look")["ticket"], "who has come later cannot put out who was there"
    connection, answer = look(watch, f"ticket={ticket}")
    program, seen = look(watch, f"key={link}")
    with closing(connection), closing(program):
        assert answer.read(5) == seen.read(5) == b"BEGIN"
        assert old.do("out", id=news[0]["id"]) is True
        for line in watch.lines:
            line.sendall(b"SECRET")
        assert len(answer.read()) <= 6 and len(seen.read()) <= 6, "what was on its way may still arrive"
    assert new.do("look") == 403 and new.back() == 403 and ask(watch, "GET", f"/live.mp4?key={link}")[0] == 403
    assert old.do("new") == [] and "error" in old.do("out", id=news[0]["id"])


def test_it_says_when_there_is_no_video(watch, monkeypatch):
    def eye(self):
        raise ConnectionRefusedError
    monkeypatch.setattr(Watch, "eye", eye)
    code, content, _ = ask(watch, "GET", f"/live.mp4?ticket={Phone(watch).enter().do('look')['ticket']}")
    assert code == 503 and b"no video" in content


class Copy:
    """The sound that the Raspberry Pi plays, as the other end of a line."""

    def __enter__(self):
        mine, self.line = socket.socketpair()
        Copy.last = self
        return mine

    def __exit__(self, *_):
        self.line.close()
        self.over = True


def hear(watch, phone):
    connection = http.client.HTTPConnection("127.0.0.1", watch.port, timeout=5)
    connection.request("GET", f"/live.pcm?ticket={phone.do('look')['ticket']}", headers=OWN)
    return connection, connection.getresponse()


def test_the_sound_comes_as_it_is_and_only_while_there_is_any(watch):
    watch.copy = Copy
    connection, answer = hear(watch, Phone(watch).enter())
    with closing(connection), answer:
        assert answer.status == 200
        line = Copy.last.line
        line.sendall(bytes(4000))
        line.sendall(b"abcdef")         # one and a half: the rest follows
        assert answer.read(4) in (b"abcd", bytes(4)), "silence costs nothing, unless it comes together with something else"
        line.sendall(b"gh" + b"last")
        data = b""
        while b"last" not in data:
            data += answer.read(4)
        assert data.endswith(b"efghlast")
    wait(lambda: getattr(Copy.last, "over", False))


def test_nobody_hears_it_without_the_code(watch):
    watch.copy = Copy
    assert ask(watch, "GET", "/live.pcm")[0] == ask(watch, "GET", "/live.pcm?ticket=x")[0] == 403


def test_the_switch_ends_the_sound_as_well(watch):
    watch.copy = Copy
    connection, answer = hear(watch, Phone(watch).enter())
    with closing(connection), answer:
        watch.settings.change(watch="off")
        assert answer.read() == b""


def test_the_page_changes_how_loud_the_raspberry_pi_is_and_where_it_plays(watch):
    class Sound:
        asked = []

        def page(self, words):
            self.asked.append(words)
            return {"level": 40, "there": True}

    phone, watch.sound = Phone(watch).enter(), Sound()
    assert phone.do("loud") == {"level": 40, "there": True}
    phone.do("loud", level=75)
    phone.do("loud", output="jack", test=True)
    assert Sound.asked == [{}, {"level": 75}, {"output": "jack"}], "and where it comes out, but it never plays a test in the middle of a film"


def test_without_the_service_there_is_no_page_about_it(tmp_path):
    watch = Watch(Settings(tmp_path / "s.json"), seal.Door(), phones=Phones(tmp_path / "p.json"), hands=Hands(), eye=Path(tmp_path / "nothing"), port=0, host="127.0.0.1")
    assert not watch.there and not watch.on
    watch.close()




def test_while_an_app_without_a_page_is_on_its_address_leads_here(watch):
    sign = module.Sign(watch, 0, "127.0.0.1")
    there = SimpleNamespace(port=sign.port)
    code, _, headers = ask(there, "GET", "/", headers={"Host": "192.168.4.1"})
    assert code == 302 and headers["Location"] == f"http://192.168.4.1:{watch.port}/"
    assert "evil" not in ask(there, "GET", "/", headers={"Host": "evil.example"})[2]["Location"]
    assert ask(there, "GET", "/api/apps")[0] == 404 and ask(there, "POST", "/api/start", "{}")[0] == 404
    port = sign.port
    sign.close()
    with socket.socket() as free:
        if sys.platform == "linux":
            free.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)      # as every server does it. It still fails while somebody listens
        free.bind(("127.0.0.1", port))      # the app that comes next may want it


def test_a_page_hears_at_once_what_changes(watch, monkeypatch):
    real = []
    monkeypatch.setattr(module.presence, "inputs", lambda: tuple(real))
    with closing(http.client.HTTPConnection("127.0.0.1", watch.port, timeout=5)) as line:
        line.request("GET", "/api/news", headers=OWN)
        answer = line.getresponse()

        def hear():
            text = answer.fp.readline()
            while not text.startswith(b"data: "):
                text = answer.fp.readline()
            return json.loads(text[6:])

        assert answer.headers["Content-Type"] == "text/event-stream" and hear()["real"] == []
        real.append("controller")
        began = time.monotonic()
        assert hear()["real"] == ["controller"] and time.monotonic() - began < 1
        watch.around.remote_at = time.monotonic
        assert hear()["real"] == ["controller", "remote"]
        watch.playing = "Arcade"
        assert hear()["app"] == "Arcade"


def test_a_phone_is_no_player_beside_a_real_controller(watch, monkeypatch):
    phone = Phone(watch).enter()
    monkeypatch.setattr(module.presence, "inputs", lambda: ("controller",))
    phone.do("hold", fingers={})
    assert watch.hands.dropped == phone.key
    watch.hands.dropped = None
    phone.do("hold", down=["a"])
    assert watch.hands.dropped is None, "but somebody may bring the buttons back"


def test_a_page_types_and_points(watch):
    phone = Phone(watch).enter()
    assert phone.do("hold", keys=["a", "Shift"]) is True and phone.do("hold", mouse={"at": [0.5, 0.25], "down": ["left"], "wheel": -1}) is True
    assert watch.hands.held == [["a", "Shift"], (0.5, 0.25, ["left"], -1)]
    assert phone.do("write", text="hello") == {"good": True, "lost": ""} and watch.hands.held[-1] == "hello"
    assert phone.do("hold", keys=["Shift", "\u4e16"]) == {"good": True, "lost": "\u4e16"}, "a key that this keyboard does not have"
    assert all("error" in phone.do("hold", **words) for words in (
        {"keys": "a"}, {"keys": [1]}, {"keys": ["a"] * 99}, {"mouse": []}, {"mouse": {"at": [2, 0]}}, {"mouse": {"at": [0, 0], "down": "left"}}, {"mouse": {"at": [0, 0], "wheel": 1e9}}))
    assert "error" in phone.do("write", text="a" * 401) and "error" in phone.do("write", text=7)


@pytest.mark.parametrize("there", [True, False])
def test_no_log_tells_what_somebody_writes(watch, monkeypatch, caplog, there):
    """Neither in the most talkative one, nor when the keyboard for Linux cannot be made."""
    def begin(*_):
        if there:
            return 7
        raise PermissionError("/dev/uinput")
    monkeypatch.setattr(hands, "os", SimpleNamespace(open=begin, write=lambda *_: None, close=lambda *_: None, access=lambda *_: True, O_WRONLY=0, O_NONBLOCK=0, O_CLOEXEC=0, W_OK=2))
    monkeypatch.setattr(hands, "ioctl", lambda *_: 0)
    monkeypatch.setattr(hands, "SLOW", 0.0)
    monkeypatch.setattr(hands, "READY", 0.0)
    caplog.set_level("DEBUG")
    watch.hands, phone, word = hands.Hands("x"), Phone(watch).enter(), "Zebra77\u00e9moon"
    assert phone.do("write", text=word)["lost"] == "\u00e9"
    for letter in word:
        phone.do("hold", keys=[letter])
        assert "error" in phone.do("hold", keys=[letter, 7])
    assert "error" in phone.do("write", text=[word]) and "error" in phone.do("write", text=word * 99)
    watch.hands.close()
    assert there or "no Phone keyboard for the page" in caplog.text, "the log is on"
    told = " ".join(record.getMessage() + str(record.exc_info or "") + str(record.args or "") for record in caplog.records) + caplog.text
    assert not [part for part in ("Zebra", "77", "moon", "\u00e9", "\\xe9") if part in told]
