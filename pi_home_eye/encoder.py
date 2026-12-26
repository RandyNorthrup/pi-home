"""The H.264 encoder of the Raspberry Pi.

It reads the buffers of the painter by itself, so no picture passes through this program.
"""

import ctypes as C
import mmap
import os
import struct

from .kernel import Trouble, ioctl, number

class _Time(C.Structure):
    _fields_ = [("seconds", C.c_long), ("micros", C.c_long)]


class _Memory(C.Union):
    _fields_ = [("offset", C.c_uint32), ("pointer", C.c_ulong), ("fd", C.c_int32)]


class _Part(C.Structure):
    _fields_ = [("used", C.c_uint32), ("length", C.c_uint32), ("m", _Memory), ("offset", C.c_uint32), ("reserved", C.c_uint32 * 11)]


class _Buffer(C.Structure):
    _fields_ = [
        ("index", C.c_uint32), ("type", C.c_uint32), ("used", C.c_uint32), ("flags", C.c_uint32), ("field", C.c_uint32), ("time", _Time),
        ("code", C.c_uint32 * 4), ("sequence", C.c_uint32), ("memory", C.c_uint32), ("parts", C.POINTER(_Part)), ("length", C.c_uint32), ("reserved", C.c_uint32 * 2),
    ]


_FORMAT_SIZE = 204 if C.sizeof(C.c_void_p) == 4 else 208
_FORMAT_AT = _FORMAT_SIZE - 200
_SET_FORMAT, _REQUEST, _QUERY = number(3, "V", 5, _FORMAT_SIZE), number(3, "V", 8, 20), number(3, "V", 9, C.sizeof(_Buffer))
_PUT, _TAKE, _START, _STOP = number(3, "V", 15, C.sizeof(_Buffer)), number(3, "V", 17, C.sizeof(_Buffer)), number(1, "V", 18, 4), number(1, "V", 19, 4)
_CONTROL, _RATE = number(3, "V", 28, 8), number(3, "V", 22, 204)
_IN, _OUT, _MMAP, _DMABUF = 10, 9, 1, 4        # as the kernel sees it: what we put in is its "output"
_KEY = 8
_BITRATE, _GOP, _HEADERS, _FORCE, _PROFILE, _LEVEL, _QP_MIN, _MODE = 0x9909CF, 0x9909CB, 0x9909E2, 0x9909E5, 0x990A6B, 0x990A67, 0x990A61, 0x9909CE
_PERIOD = 0x990A66
GOP = 5         # seconds until a player that has lost its way can begin again by itself. Whoever comes gets such a picture at once


class Encoder:
    """The H.264 encoder of the Raspberry Pi. ``targets`` are the buffers of the painter."""

    def __init__(self, width, height, targets, *, rate=30, bitrate=4_000_000, device="/dev/video11"):
        self.fd = os.open(device, os.O_RDWR | os.O_NONBLOCK | os.O_CLOEXEC)
        self.free, self._sizes = list(range(len(targets))), (targets[0][1] * height, targets)
        self._format(_IN, width, height, b"BGR4", targets[0][1], targets[0][1] * height)
        self._format(_OUT, width, height, b"H264", 0, 512 * 1024)
        for control, value in ((_BITRATE, bitrate), (_HEADERS, 1), (_PROFILE, 1), (_LEVEL, 11), (_PERIOD, rate * GOP), (_GOP, rate * GOP)):
            self.set(control, value)
        ioctl(self.fd, _RATE, struct.pack("IIIII", _IN, 0x1000, 0, 1, rate).ljust(204, b"\0"))
        self._request(_IN, len(targets), _DMABUF)
        self._maps = [self._map(index) for index in range(self._request(_OUT, 4, _MMAP))]
        for kind in (_OUT, _IN):
            ioctl(self.fd, _START, struct.pack("i", kind))
        for index in range(len(self._maps)):
            self._give(index)

    def set(self, control, value):
        ioctl(self.fd, _CONTROL, struct.pack("Ii", control, value))

    def _format(self, kind, width, height, form, pitch, size):
        body = struct.pack("=II4sII", width, height, form, 1, 8) + struct.pack("=II12x", size, pitch) + bytes(140) + bytes((1,))
        answer = ioctl(self.fd, _SET_FORMAT, (struct.pack("I", kind).ljust(_FORMAT_AT, b"\0") + body).ljust(_FORMAT_SIZE, b"\0"))
        got = struct.unpack_from("=II4sIIII", answer, _FORMAT_AT)
        if got[:3] != (width, height, form) or pitch and got[6] != pitch:
            raise Trouble(f"the encoder wants something else: {got}")

    def _request(self, kind, count, memory):
        return struct.unpack("5I", ioctl(self.fd, _REQUEST, struct.pack("5I", count, kind, memory, 0, 0)))[0]

    def _buffer(self, kind, index, memory):
        part = _Part()
        buffer = _Buffer(index=index, type=kind, memory=memory, field=1, length=1, parts=C.pointer(part))
        return buffer, part

    def _map(self, index):
        buffer, part = self._buffer(_OUT, index, _MMAP)
        ioctl(self.fd, _QUERY, buffer)
        return mmap.mmap(self.fd, part.length, offset=part.m.offset)

    def _give(self, index):
        buffer, _ = self._buffer(_OUT, index, _MMAP)
        ioctl(self.fd, _PUT, buffer)

    def put(self, number, when):
        """A finished picture. Its buffer is free again once ``back`` has seen that."""
        self.free.remove(number)
        size, targets = self._sizes
        buffer, part = self._buffer(_IN, number, _DMABUF)
        part.m.fd, part.used, part.length = targets[number][0], size, size
        buffer.time = _Time(int(when), int(when % 1 * 1e6))
        ioctl(self.fd, _PUT, buffer)

    def quality(self, bitrate):
        self.set(_BITRATE, bitrate)

    def begin_again(self):
        """The next picture is one that a player can begin with."""
        self.set(_FORCE, 1)

    def back(self):
        """See which pictures the encoder does not need any more."""
        while (done := self._done(_IN, _DMABUF)) is not None:
            self.free.append(done[0].index)

    def take(self):
        """The finished parts of the video, as (bytes, whether one can begin with it, time)."""
        found = []
        while (done := self._done(_OUT, _MMAP)) is not None:
            buffer, part = done
            found.append((self._maps[buffer.index][:part.used], bool(buffer.flags & _KEY), buffer.time.seconds + buffer.time.micros / 1e6))
            self._give(buffer.index)
        return found

    def _done(self, kind, memory):
        buffer, part = self._buffer(kind, 0, memory)
        try:
            ioctl(self.fd, _TAKE, buffer)
        except BlockingIOError:
            return None
        return buffer, part

    def close(self):
        for kind in (_IN, _OUT):
            ioctl(self.fd, _STOP, struct.pack("i", kind))
        for one in self._maps:
            one.close()
        os.close(self.fd)
