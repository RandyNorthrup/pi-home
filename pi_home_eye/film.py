"""Puts H.264 into MP4, in pieces that a browser, VLC or OBS can play while they arrive.

There is one piece for each picture, so nothing waits for the next one.
"""

import struct

SCALE = 90_000              # steps of a second
_KEY, _PLAIN = 0x02000000, 0x01010000       # a player can begin with this picture, or needs the ones before


def _box(kind, *parts):
    body = b"".join(parts)
    return struct.pack(">I4s", 8 + len(body), kind) + body


def _full(kind, version, flags, *parts):
    return _box(kind, struct.pack(">I", version << 24 | flags), *parts)


def units(data):
    """The parts of H.264 between its start codes."""
    found, at = [], data.find(b"\0\0\1")
    while at >= 0:
        end = data.find(b"\0\0\1", at + 3)
        found.append(bytes(data[at + 3:end if end >= 0 else len(data)]).rstrip(b"\0") if end >= 0 else bytes(data[at + 3:]))
        at = end
    return [unit for unit in found if unit]


class Film:
    """One video. ``begin`` is what every player needs first, once ``add`` has seen the first picture."""

    def __init__(self, width, height):
        self.width, self.height = width, height
        self.begin, self.codecs = b"", ""
        self._facts, self._count, self._zero, self._end = None, 0, None, None

    def pause(self):
        """Nobody looks any more. Whoever comes next begins with the next picture, and it does not last as long as the pause."""
        self._end = None

    def add(self, data, key, when, length):
        """The piece for one picture. ``when`` and ``length`` are in seconds.

        There is never a gap between two pictures, because a browser would then wait for
        the next one that it can begin with. If one comes late, the piece is longer.
        """
        parts, kept = units(data), []
        for part in parts:
            kind = part[0] & 31
            if kind in (7, 8):
                self._facts = (part, self._facts[1]) if kind == 7 and self._facts else (part, b"") if kind == 7 else (self._facts[0], part)
            elif kind != 9:
                kept.append(part)
        if not self.begin and self._facts and self._facts[1]:
            self._start(*self._facts)
        if self._end is None:
            self._end = round(when * SCALE)
            self._zero = self._end if self._zero is None else self._zero
        begin, least = self._end, round(length * SCALE / 2)
        self._end = max(begin + least, round((when + length) * SCALE))
        self._count += 1
        body = b"".join(struct.pack(">I", len(part)) + part for part in kept)
        return self._piece(body, key, begin - self._zero, self._end - begin)

    def _piece(self, body, key, begin, length):
        def moof(offset):
            return _box(
                b"moof", _full(b"mfhd", 0, 0, struct.pack(">I", self._count)),
                _box(b"traf", _full(b"tfhd", 0, 0x020000, struct.pack(">I", 1)), _full(b"tfdt", 1, 0, struct.pack(">Q", begin)),
                     _full(b"trun", 0, 0x000701, struct.pack(">IiIII", 1, offset, length, len(body), _KEY if key else _PLAIN))))
        return moof(len(moof(0)) + 8) + struct.pack(">I4s", 8 + len(body), b"mdat") + body

    def _start(self, sps, pps):
        self.codecs = "avc1." + sps[1:4].hex().upper()
        unity = struct.pack(">9I", 0x10000, 0, 0, 0, 0x10000, 0, 0, 0, 0x40000000)
        size = struct.pack(">HH", self.width, self.height)
        facts = _box(b"avcC", bytes((1, *sps[1:4], 0xFF, 0xE1)), struct.pack(">H", len(sps)), sps, b"\1", struct.pack(">H", len(pps)), pps)
        # The colors are those of BT.709, in the narrow range.
        entry = _box(b"avc1", bytes(6), struct.pack(">H", 1), bytes(16), size, struct.pack(">IIIH", 0x480000, 0x480000, 0, 1), bytes(32), struct.pack(">Hh", 24, -1),
                     facts, _box(b"colr", b"nclx", struct.pack(">HHHB", 1, 1, 1, 0)))
        table = _box(b"stbl", _full(b"stsd", 0, 0, struct.pack(">I", 1), entry), _full(b"stts", 0, 0, bytes(4)), _full(b"stsc", 0, 0, bytes(4)),
                     _full(b"stsz", 0, 0, bytes(8)), _full(b"stco", 0, 0, bytes(4)))
        media = _box(b"mdia", _full(b"mdhd", 0, 0, struct.pack(">IIIIHH", 0, 0, SCALE, 0, 0x55C4, 0)), _full(b"hdlr", 0, 0, bytes(4), b"vide", bytes(12), b"display\0"),
                     _box(b"minf", _full(b"vmhd", 0, 1, bytes(8)), _box(b"dinf", _full(b"dref", 0, 0, struct.pack(">I", 1), _full(b"url ", 0, 1))), table))
        track = _box(b"trak", _full(b"tkhd", 0, 3, struct.pack(">IIIII", 0, 0, 1, 0, 0), bytes(16), unity, struct.pack(">II", self.width << 16, self.height << 16)), media)
        self.begin = _box(b"ftyp", b"iso5", struct.pack(">I", 512), b"iso5iso6mp41") + _box(
            b"moov", _full(b"mvhd", 0, 0, struct.pack(">IIIIIH", 0, 0, SCALE, 0, 0x10000, 0x0100), bytes(10), unity, bytes(24), struct.pack(">I", 2)),
            track, _box(b"mvex", _full(b"trex", 0, 0, struct.pack(">IIIII", 1, 1, 0, 0, 0))))
