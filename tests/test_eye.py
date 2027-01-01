"""The service that makes a video of the display, with stand-ins for the hardware."""

import ctypes
import json
import os
from pathlib import Path
import socket
import struct
import threading
import time

import pytest

from pi_home_eye import display, service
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


# -- what is on the display -----------------------------------------------------------------
class Kernel:
    """Answers what ``display`` asks, for planes whose facts are in ``planes``."""
    NAMES = ("type", "FB_ID", "CRTC_ID", "CRTC_X", "CRTC_Y", "CRTC_W", "CRTC_H", "SRC_X", "SRC_Y", "SRC_W", "SRC_H", "alpha", "rotation", "zpos")

    def __init__(self, *planes):
        self.planes, self.asked = dict(enumerate(planes, 70)), []

    def __call__(self, fd, number, data=None):
        self.asked.append(number)
        if number == display._PLANES:
            address, room = struct.unpack("QI4x", data)
            self._write(address, "I", list(self.planes)[:room])
            return struct.pack("QI4x", address, len(self.planes))
        if number == display._PLANE:
            plane = struct.unpack("6IQ", data)[0]
            facts = self.planes[plane]
            return struct.pack("6IQ", plane, facts.get("CRTC_ID", 0), facts.get("FB_ID", 0), 0, 0, 0, 0)
        if number == display._PROPERTIES:
            names, values, room, plane, _ = struct.unpack("QQIII4x", data)
            facts = self.planes[plane]
            has = [at for at, name in enumerate(self.NAMES) if name in facts][:room]
            self._write(names, "I", [at + 1 for at in has])
            self._write(values, "Q", [facts[self.NAMES[at]] & (1 << 64) - 1 for at in has])
            return struct.pack("QQIII4x", names, values, len(has), plane, 0)
        if number == display._PROPERTY:
            return struct.pack("QQII32sII", 0, 0, 0, 0, self.NAMES[struct.unpack("QQII32sII", data)[2] - 1].encode(), 0, 0)
        return data

    @staticmethod
    def _write(address, kind, numbers):
        data = struct.pack(f"{len(numbers)}{kind}", *numbers)
        ctypes.memmove(address, data, len(data))


def plane(fb, **more):
    """One that fills the display with the whole of its picture."""
    whole = {"CRTC_X": 0, "CRTC_Y": 0, "CRTC_W": 1280, "CRTC_H": 720, "SRC_X": 0, "SRC_Y": 0, "SRC_W": 1280 << 16, "SRC_H": 720 << 16}
    return {"type": 1, "FB_ID": fb, "CRTC_ID": 9 if fb else 0, **whole, "alpha": 0xFFFF, "zpos": 0, **more}


@pytest.fixture()
def see(monkeypatch):
    """Makes a display that shows these planes."""
    def make(*planes):
        kernel = Kernel(*planes)
        monkeypatch.setattr(display, "ioctl", kernel)
        monkeypatch.setattr(os, "O_CLOEXEC", 0, raising=False)
        return display.Display(os.devnull), kernel
    return make


def test_it_tells_what_lies_on_what(see):
    it, _ = see(plane(0), plane(8, zpos=3, alpha=0x8000, CRTC_X=-20, CRTC_W=200, CRTC_H=100, SRC_X=5 << 16, SRC_W=100 << 16, SRC_H=50 << 16), plane(7), plane(6, CRTC_ID=12))
    try:
        layers, crtc = it.layers()
        assert crtc == 9 and [layer.fb for layer in layers] == [7, 8], "from the back to the front, and nothing that is on another display"
        assert layers[1].place == (-20, 0, 200, 100) and layers[1].part == (5, 0, 100, 50) and abs(layers[1].alpha - 0.5) < 0.001
        assert it.numbers() == [7, 8]
    finally:
        it.close()


def test_a_plane_that_has_no_order_and_no_transparency_is_like_any_other(see):
    facts = plane(7)
    del facts["zpos"], facts["alpha"]
    it, _ = see(facts)
    try:
        assert it.layers() == ([Layer(7, (0, 0, 1280, 720), (0, 0, 1280, 720), 0, 1.0)], 9)
    finally:
        it.close()


def test_a_game_may_show_a_smaller_part_of_its_picture_at_any_moment(see):
    it, kernel = see(plane(0), plane(7))
    try:
        for lines, fb in ((720, 7), (648, 8), (600, 7), (720, 8)):      # one right after the other: a game that has much to do draws fewer lines
            kernel.planes[71] |= {"FB_ID": fb, "SRC_H": lines << 16}
            (layer,), _ = it.layers()
            assert (layer.fb, layer.part) == (fb, (0, 0, 1280, lines)), "the display stretches these lines, and so must the video"
    finally:
        it.close()


def test_only_planes_that_are_in_use_are_asked_every_time(see):
    it, kernel = see(*[plane(0)] * 20, plane(7))
    try:
        it.layers()
        del kernel.asked[:]
        it.layers()
        assert kernel.asked == [display._PROPERTIES], "there are dozens, and this is asked for every picture"
        kernel.planes[90] = plane(0)
        kernel.planes[75] = plane(5)
        assert it.layers() == ([], 0) and [layer.fb for layer in it.layers()[0]] == [5], "another app has come, on a plane of its own"
    finally:
        it.close()


# -- the whole service ----------------------------------------------------------------------
class Screen:
    """A display that shows a new picture 60 times a second."""

    def __init__(self):
        self.shows, self.asked = [Layer(5, (0, 0, 1280, 720), (0, 0, 1280, 720), 0, 1.0)], 0

    def layers(self):
        return list(self.shows), 9 if self.shows else 0

    def numbers(self):
        return [layer.fb for layer in self.shows]

    def size(self, crtc):
        self._must_exist(crtc)
        return 1280, 720, 60.0

    def _must_exist(self, crtc):
        if crtc != 9:
            raise ValueError(f"{crtc} is not in list")      # as the real one says it

    def picture(self, fb):
        self.asked += 1
        return Picture(1280, 720, 0, (), (), (), 0)

    def count(self, crtc):
        self._must_exist(crtc)
        return int(time.monotonic() * 60)

    def wait(self, crtc, count):
        self._must_exist(crtc)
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


def first_piece(film):
    start = film[film.index(b"moof") - 4:]
    size = struct.unpack(">I", start[:4])[0]
    return start[:size + struct.unpack(">I", start[size:size + 4])[0]]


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
        assert times(first_piece(film))[2], "and the first picture is one that a player can begin with"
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
        read(line, 1.0)
        painted = len(running.painter.painted)
        assert painted <= 1 + 1.0 / service.AGAIN + 1, "the same picture goes into the video again, and it is only drawn a few times a second"
        running.display.shows[0] = running.display.shows[0]._replace(fb=6)
        read(line, 0.2)
        assert [fbs for _, fbs in running.painter.painted[painted:]][:2] in ([[6]], [[6], [6]]), "another one is drawn at once"


def test_a_program_that_draws_into_one_buffer_all_the_time_does_not_stand_still(running):
    with running.join() as line:
        read(line, 1.0)
    assert len(running.painter.painted) >= 0.8 / service.AGAIN, "nothing tells that there is something new in it, so it is drawn anew"


class Two(Screen):
    """An app with two buffers, which shows another picture each time."""

    def layers(self):
        layers, crtc = super().layers()
        return [layers[0]._replace(fb=5 + self.count(crtc) % 2)], crtc

    def numbers(self):
        return [layer.fb for layer in self.layers()[0]]


class HandedIn(Two):
    """The same app as the kernel really shows it: as soon as the next picture is handed in, that one's number is there."""

    def layers(self):
        layers, crtc = Screen.layers(self)
        return [layers[0]._replace(fb=5 + (self.count(crtc) + 1) % 2)], crtc

    def numbers(self):
        return [5 + int(time.monotonic() * 60 + 1 - 0.1) % 2]       # it needs a tenth of a picture to draw


@pytest.mark.parametrize("app", [Two, HandedIn])
@pytest.mark.parametrize("running", [service.LARGE, service.SMALL], indirect=True)
def test_an_app_with_two_buffers_does_not_stand_still(running, app):
    running.display.__class__ = app
    painted = 0
    with running.join() as line:
        for _ in range(3):                  # a computer that is busy with something else may miss some. Standing still fails every time
            begin = len(running.painter.painted)
            read(line, 1.0)
            painted = max(painted, len(running.painter.painted) - begin)
            if painted > running.kind.rate * 0.7:
                break
    assert painted > running.kind.rate * 0.7, "every picture of the video is a new one, although it always comes from the same buffer"


def test_whoever_comes_later_does_not_see_what_was_there_before(running, monkeypatch):
    monkeypatch.setattr(service, "AGAIN", 60)
    with running.join() as line:
        read(line, 0.3)
    painted = len(running.painter.painted)
    time.sleep(0.2)
    with running.join() as line:            # the app has gone on in the meantime, and has stopped at the same buffer
        film = read(line, 0.3)
    assert len(running.painter.painted) == painted + 1
    _, length, begins, _ = times(first_piece(film))
    assert begins and length < 0.1 * SCALE, "the first picture does not last as long as nobody has looked"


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
