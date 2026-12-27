"""Tells what is on the display, whoever has put it there. It never changes anything.

The display belongs to the app that is on. The kernel lets only a program with
CAP_SYS_ADMIN look at the buffers of another one.
"""

import ctypes as C
import errno
import os
import struct
import time
from typing import NamedTuple

from .kernel import ioctl, number

_CAP, _CLOSE, _TO_FD = number(1, "d", 0x0D, 16), number(1, "d", 0x09, 8), number(3, "d", 0x2D, 12)
_DROP_MASTER = number(0, "d", 0x1F, 0)
_WAIT = number(3, "d", 0x3A, 8 + 2 * C.sizeof(C.c_long))
_RESOURCES, _CRTC, _PLANES, _PLANE, _BUFFER = number(3, "d", 0xA0, 64), number(3, "d", 0xA1, 104), number(3, "d", 0xB5, 16), number(3, "d", 0xB6, 32), number(3, "d", 0xCE, 104)
_PROPERTIES, _PROPERTY = number(3, "d", 0xB9, 32), number(3, "d", 0xAA, 64)
_UNIVERSAL_PLANES, _ATOMIC, _IS_PLANE = 2, 3, 0xEEEEEEEE
LINEAR, INVALID = 0, 0x00FFFFFFFFFFFFFF
_WANTED = ("CRTC_X", "CRTC_Y", "CRTC_W", "CRTC_H", "SRC_X", "SRC_Y", "SRC_W", "SRC_H", "zpos", "alpha")
MOMENT = 0.5            # seconds


class Layer(NamedTuple):
    """One of the pictures that the display lays on top of each other."""
    fb: int
    place: tuple        # x, y, width, height on the display
    part: tuple         # x, y, width, height in its own picture
    height: int         # the highest is in front
    alpha: float


class Picture(NamedTuple):
    """A buffer that the display shows."""
    width: int
    height: int
    form: int           # DRM_FORMAT_...
    fds: tuple
    pitches: tuple
    offsets: tuple
    modifier: int


class Display:
    """Tells what the display shows. It never changes anything there."""

    def __init__(self, card="/dev/dri/card0"):
        self.fd = os.open(card, os.O_RDWR | os.O_CLOEXEC)
        try:
            ioctl(self.fd, _DROP_MASTER)      # whoever opens the display while nobody has it becomes its owner, and the next app could not draw
        except OSError:
            pass                                    # somebody has it
        ioctl(self.fd, _CAP, struct.pack("QQ", _UNIVERSAL_PLANES, 1))
        ioctl(self.fd, _CAP, struct.pack("QQ", _ATOMIC, 1))
        self.planes, self._names, self._pipes = self._find(), {}, {}
        self._known = {}        # where each plane was, and until when that counts
        self._used, self._until = self.planes, 0.0      # there are dozens of planes, and an app uses one or two. The others are looked at only now and then

    def _find(self):
        numbers = (C.c_uint32 * 64)()
        _, count = struct.unpack("QI4x", ioctl(self.fd, _PLANES, struct.pack("QI4x", C.addressof(numbers), len(numbers))))
        return tuple(numbers[:min(count, len(numbers))])

    def _pipe(self, crtc):
        """The kernel counts what can show a picture, and wants that number for ``wait``."""
        numbers = (C.c_uint32 * 16)()
        answer = ioctl(self.fd, _RESOURCES, struct.pack("4Q8I", 0, C.addressof(numbers), 0, 0, 0, len(numbers), 0, 0, 0, 0, 0, 0))
        return list(numbers[:struct.unpack("4Q8I", answer)[5]]).index(crtc)

    def _facts(self, plane):
        """What the kernel says about a plane, by name."""
        names, values = (C.c_uint32 * 64)(), (C.c_uint64 * 64)()
        answer = ioctl(self.fd, _PROPERTIES, struct.pack("QQIII4x", C.addressof(names), C.addressof(values), 64, plane, _IS_PLANE))
        return {self._name(names[at]): values[at] for at in range(min(64, struct.unpack("QQIII4x", answer)[2]))}

    def _name(self, number):
        if number not in self._names:
            answer = ioctl(self.fd, _PROPERTY, struct.pack("QQII32sII", 0, 0, number, 0, b"", 0, 0))
            self._names[number] = struct.unpack("QQII32sII", answer)[4].split(b"\0")[0].decode()
        return self._names[number]

    def _buffer(self, plane):
        """(where a plane is shown, the number of its buffer)"""
        _, where, fb, *_ = struct.unpack("6IQ", ioctl(self.fd, _PLANE, struct.pack("6IQ", plane, 0, 0, 0, 0, 0, 0)))
        return where, fb

    def numbers(self):
        """Only the numbers of the buffers that are on the display now, in no order that means anything. That costs half of ``layers``."""
        return sorted(fb for _, fb in map(self._buffer, self._used) if fb)

    def layers(self):
        """What is on the display now, from the back to the front, and the CRTC that shows it."""
        found, crtc, used = [], 0, set()
        everything = time.monotonic() > self._until
        for plane in self.planes if everything else self._used:
            where, fb = self._buffer(plane)
            if not fb or crtc and where != crtc:
                continue
            used.add(plane)
            crtc = where
            found.append(Layer(fb, *self._place(plane)))
        if everything or not used:
            self._used, self._until = tuple(used), time.monotonic() + MOMENT if used else 0.0
            self._known = {plane: self._known[plane] for plane in used}
        return sorted(found, key=lambda layer: layer.height), crtc

    def _place(self, plane):
        """Where a plane is on the display. That is much to ask, and an app hardly ever moves one. So the answer counts for a moment."""
        place, until = self._known.get(plane, (None, 0))
        if time.monotonic() > until:
            facts = self._facts(plane)
            x, y, *size = (_signed(facts.get(name, 0)) for name in _WANTED[:4])
            part = tuple(facts.get(name, 0) / 65536 for name in _WANTED[4:8])
            place = (x, y, *size), part, facts.get("zpos", 0), facts.get("alpha", 0xFFFF) / 0xFFFF
            self._known[plane] = place, time.monotonic() + MOMENT
        return place

    def size(self, crtc):
        """Width, height and pictures a second of the display."""
        answer = ioctl(self.fd, _CRTC, struct.pack("QIIIIIII68s", 0, 0, crtc, 0, 0, 0, 0, 0, b""))
        clock, width, _, _, total, _, height, _, _, lines, _, _, _ = struct.unpack_from("I5H5HII", answer, 36)
        return width, height, clock * 1000 / max(1, total * lines)

    def picture(self, fb):
        """The buffer behind a number. Whoever asks closes its fds."""
        answer = struct.unpack("5I4I4I4I4x4Q", ioctl(self.fd, _BUFFER, struct.pack("5I4I4I4I4x4Q", fb, *(0,) * 20)))
        _, width, height, form, _ = answer[:5]
        handles, pitches, offsets, modifier = [one for one in answer[5:9] if one], answer[9:13], answer[13:17], answer[17]
        if not handles:
            raise PermissionError(errno.EPERM, "only a program with CAP_SYS_ADMIN may see the display")
        fds = []
        try:
            for handle in handles:
                fds.append(struct.unpack("IIi", ioctl(self.fd, _TO_FD, struct.pack("IIi", handle, os.O_CLOEXEC, -1)))[2])
        except OSError:
            for fd in fds:
                os.close(fd)
            raise
        finally:
            for handle in set(handles):
                ioctl(self.fd, _CLOSE, struct.pack("II", handle, 0))
        count = len(handles)
        return Picture(width, height, form, tuple(fds), pitches[:count], offsets[:count], modifier)

    def count(self, crtc):
        """How many pictures the display has shown."""
        return self._ask_count(1, crtc, 0)[1]

    def wait(self, crtc, count):
        """Until the display has shown so many pictures. Returns the time of the last one, in seconds, and its number."""
        return self._ask_count(0, crtc, count)

    def _ask_count(self, how, crtc, count):
        """how: 0 for a number, 1 for so many from now on."""
        if crtc not in self._pipes:
            self._pipes[crtc] = self._pipe(crtc)
        _, number, seconds, micros = struct.unpack("IIll", ioctl(self.fd, _WAIT, struct.pack("IIll", how | self._pipes[crtc] << 1, count & 0xFFFFFFFF, 0, 0)))
        return seconds + micros / 1e6, number

    def close(self):
        os.close(self.fd)


def _signed(value):
    return value - (1 << 64) if value >> 63 else value
