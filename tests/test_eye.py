"""The service that makes a video of the display, with stand-ins for the hardware."""

import json
from pathlib import Path
import socket
import struct
import threading
import time

import pytest

from pi_home_eye import service
from pi_home_eye.display import Layer, Picture
from pi_home_eye.film import SCALE, Film, units

VIDEO = (Path(__file__).with_name("video.h264")).read_bytes()      # twelve pictures. The first and the seventh are ones that a player can begin with


def pictures():
    """[(H.264, whether a player can begin with it)]"""
    found, head = [], b""
    for unit in units(VIDEO):
        if unit[0] & 31 in (7, 8):
            head += b"\0\0\0\1" + unit
        else:
            found.append((head + b"\0\0\0\1" + unit, unit[0] & 31 == 5))
            head = b""
    return found


def boxes(data):
    """[(kind, content)]"""
    found = []
    while data:
        size, kind = struct.unpack(">I4s", data[:8])
        found.append((kind.decode(), data[8:size]))
        data = data[size:]
    return found


def inside(data, *way):
    for kind in way:
        data = dict(boxes(data))[kind]
    return data


# -- the MP4 file ---------------------------------------------------------------------------
def test_the_film_begins_with_what_a_player_needs():
    film = Film(64, 64)
    film.add(*pictures()[0], 5.0, 1 / 30)
    assert [kind for kind, _ in boxes(film.begin)] == ["ftyp", "moov"]
    assert film.codecs.startswith("avc1.42C0") and len(film.codecs) == 11
    entry = inside(film.begin, "moov", "trak", "mdia", "minf", "stbl", "stsd")
    assert b"avc1" in entry and units(VIDEO)[0] in entry and units(VIDEO)[1] in entry, "it has the facts about the video in it"


def times(piece):
    """(when it begins, how long it lasts, whether a player can begin with it, its content)"""
    parts = inside(piece, "moof", "traf")
    _, _, _, length, size, flags = struct.unpack(">IIiIII", inside(parts, "trun"))
    content = dict(boxes(piece))["mdat"]
    assert size == len(content)
    return struct.unpack(">IQ", inside(parts, "tfdt"))[1], length, flags == 0x02000000, content


def test_each_picture_is_a_piece_of_its_own():
    film = Film(64, 64)
    found = [times(film.add(data, key, 100 + number / 30, 1 / 30)) for number, (data, key) in enumerate(pictures())]
    assert [key for _, _, key, _ in found] == [True, *[False] * 5, True, *[False] * 5]
    assert found[0][0] == 0 and all(abs(length - SCALE / 30) <= 1 for _, length, _, _ in found)
    size, = struct.unpack(">I", found[3][3][:4])
    assert size == len(found[3][3]) - 4 and b"\0\0\1" not in found[3][3][:8], "with its length in front, and without a start code"


def test_there_is_never_a_gap_between_two_pictures():
    film = Film(64, 64)
    found = [times(film.add(*pictures()[number], when, 1 / 30)) for number, when in enumerate((7.0, 7.033, 7.4, 7.41, 7.42))]
    assert all(begin + length == after for (begin, length, *_), (after, *_) in zip(found, found[1:], strict=False)), "a browser would stop there"
    assert abs(sum(found[-1][:2]) / SCALE - 0.4533) < 0.02, "and it does not fall behind either"


# -- how good it is -------------------------------------------------------------------------
def test_a_slow_network_gets_a_smaller_video_and_later_a_better_one_again():
    quality = service.Quality(4_000_000)
    assert quality.ask(0.1, 10) is None
    assert quality.ask(0.6, 11) == 2_800_000 and quality.ask(0.6, 11.5) is None, "not at every picture"
    for second in range(12, 40):
        quality.ask(2.0, second)
    assert quality.now == service.LEAST
    assert quality.ask(0, 41) is None, "it waits until it has been quiet for a while"
    assert quality.ask(0, 50) == 875_000
    for second in range(51, 200):
        quality.ask(0, second)
    assert quality.now == 4_000_000


# -- the whole service ----------------------------------------------------------------------
class Screen:
    """A display that shows a new picture 60 times a second."""

    def __init__(self):
        self.shows, self.asked = [Layer(5, (0, 0, 1280, 720), (0, 0, 1280, 720), 0, 1.0)], 0

    def layers(self):
        return list(self.shows), 9 if self.shows else 0

    def size(self, crtc):
        return 1280, 720, 60.0

    def picture(self, fb):
        self.asked += 1
        return Picture(1280, 720, 0, (), (), (), 0)

    def count(self, crtc):
        return int(time.monotonic() * 60)

    def wait(self, crtc, count):
        time.sleep(max(0, count / 60 - time.monotonic()))
        return count / 60, count

    def close(self):
        pass


class Paint:
    def __init__(self, width, height, count):
        self.targets, self.painted = [None] * count, []

    def paint(self, number, pictures, size):
        self.painted.append((number, [layer.fb for layer, _ in pictures]))


class Encode:
    """Has a finished picture ready at once. ``fd`` is one that ``select`` can wait for."""

    def __init__(self, width, height, targets, rate, bitrate):
        self.free, self.sizes, self.again, self._done, self._at = list(range(len(targets))), [], 0, [], 0
        self.made = width, height, rate, bitrate
        self.fd, self._bell = socket.socketpair()

    def put(self, number, when):
        self.free.remove(number)
        self._done.append((number, when))
        self._bell.send(b".")

    def back(self):
        pass

    def quality(self, bits):
        self.sizes.append(bits)

    def begin_again(self):
        self.again, self._at = self.again + 1, 0

    def take(self):
        found = []
        for number, when in self._done:
            self.fd.recv(1)
            self.free.append(number)
            found.append((*pictures()[self._at % 6], when))
            self._at += 1
        self._done = []
        return found

    def close(self):
        self.fd.close()
        self._bell.close()


@pytest.fixture()
def running(monkeypatch, request):
    monkeypatch.setattr(service, "PATIENCE", 0.3)
    line = socket.create_server(("127.0.0.1", 0))
    it = service.Service(line, Screen(), painter=Paint, encoder=Encode, kind=getattr(request, "param", service.LARGE))
    thread = threading.Thread(target=it.run, daemon=True)
    thread.start()
    it.thread = thread
    it.join = lambda: socket.create_connection(line.getsockname(), timeout=5)
    yield it
    thread.join(5)
    assert not thread.is_alive()
    it.close()
    line.close()


def read(line, seconds):
    data, until = b"", time.monotonic() + seconds
    while time.monotonic() < until:
        data += line.recv(65536)
    return data


def whole(data):
    """Without the piece that has not come completely."""
    at = 0
    while at + 8 <= len(data) and at + struct.unpack(">I", data[at:at + 4])[0] <= len(data):
        at += struct.unpack(">I", data[at:at + 4])[0]
    return data[:at]


def test_everybody_gets_a_video_from_its_beginning(running):
    with running.join() as first:
        data = read(first, 0.5)
        with running.join() as second:
            more = read(second, 0.4)
    for one, least in (data, 10), (more, 7):
        facts, _, film = one.partition(b"\n")
        assert json.loads(facts) == {"codecs": codecs(), "width": 1280, "height": 720}
        kinds = [kind for kind, _ in boxes(whole(film))]
        assert kinds[:4] == ["ftyp", "moov", "moof", "mdat"] and kinds.count("moof") >= least
        start = whole(film)[whole(film).index(b"moof") - 4:]
        size = [struct.unpack(">I", start[:4])[0]]
        size.append(struct.unpack(">I", start[size[0]:size[0] + 4])[0])
        assert times(start[:sum(size)])[2], "and the first picture is one that a player can begin with"
    assert running.encoder.again >= 2


@pytest.mark.parametrize("running", [service.SMALL], indirect=True)
def test_the_small_video_leaves_the_graphics_chip_to_the_app(running):
    with running.join() as line:
        facts, _, film = read(line, 1).partition(b"\n")
    assert (json.loads(facts)["width"], json.loads(facts)["height"]) == (640, 360) == running.encoder.made[:2]
    assert running.encoder.made[3] <= service.LARGE.best / 4
    assert 10 <= [kind for kind, _ in boxes(whole(film))].count("moof") <= 18, "15 pictures a second, however fast the display is"


def codecs():
    film = Film(1, 1)
    film.add(*pictures()[0], 0, 1)
    return film.codecs


def test_it_ends_when_nobody_looks_any_more(running):
    with running.join() as line:
        read(line, 0.5)
        assert running.thread.is_alive()
    running.thread.join(2)
    assert not running.thread.is_alive()


def test_a_display_that_stands_still_costs_next_to_nothing(running):
    with running.join() as line:
        read(line, 0.3)
        assert len(running.painter.painted) == 1, "the same picture goes into the video again"
        running.display.shows[0] = running.display.shows[0]._replace(fb=6)
        read(line, 0.2)
        assert [fbs for _, fbs in running.painter.painted] == [[5], [6]]


def test_the_video_goes_on_while_no_app_has_the_display(running):
    with running.join() as line:
        read(line, 0.2)
        running.display.shows = []
        assert whole(read(line, 0.3)[0:]) is not None
        assert running.painter.painted[-1][1] == [], "it is black"
        running.display.shows = [Layer(8, (0, 0, 1280, 720), (0, 0, 1280, 720), 0, 1.0)]
        read(line, 0.3)
        assert running.painter.painted[-1][1] == [8]


def test_somebody_who_cannot_keep_up_misses_something():
    class Line:
        room, got = 700, b""

        def send(self, data):
            if self.room is None:
                raise BrokenPipeError
            if not self.room:
                raise BlockingIOError
            sent = bytes(data[:self.room])
            self.room, self.got = self.room - len(sent), self.got + sent
            return len(sent)

        def setblocking(self, _):
            pass

        def setsockopt(self, *_):
            pass

    line = Line()
    viewer = service.Viewer(line)
    viewer.give(b"a" * 1000)
    viewer.give(b"b" * 500)
    assert viewer.push() and viewer.size == 800 and viewer.waits
    viewer.drop()
    assert viewer.size == 300, "what is on its way has to arrive as a whole"
    viewer.give(b"c" * 10)
    line.room = 5000
    assert viewer.push() and not viewer.waits and line.got == b"a" * 1000 + b"c" * 10
    viewer.give(b"d")
    line.room = None
    assert not viewer.push(), "and somebody who has gone is not there any more"
