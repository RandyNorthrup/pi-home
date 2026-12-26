"""Keeps the pages alive when somebody in the network sends too much, too slowly or too often.

The servers of Python wait for as long as somebody sends a letter now and then, take
megabytes of headers, and start a thread for whoever knocks. Any of these fills the
memory of a Raspberry Pi. So a request has to arrive within some seconds, its head may
not be large, and only so many people are served at the same time.
"""

import io
import threading
import time

HEAD_MOST, HEAD_TIME = 16_384, 10.0     # bytes and seconds that everything above the content of a request may take
QUIET = 20.0                            # seconds without a single byte until nobody waits any more
SLOWEST = 4_000                         # bytes per second. Even Bluetooth is thirty times as fast
TOGETHER, EACH = 48, 16                 # connections at the same time, of all and of one address
BUFFER = 8_192


class Line(io.RawIOBase):
    """What comes in over a connection, for a limited time and up to a limited size."""

    def __init__(self, connection):
        self.connection = connection
        self.expect(HEAD_MOST, HEAD_TIME)

    def expect(self, most, seconds):
        self.most, self.until = most, time.monotonic() + seconds

    def readable(self):
        return True

    def readinto(self, buffer):
        left = self.until - time.monotonic()
        if left <= 0 or self.most <= 0:
            raise TimeoutError("too slow or too much")
        if left < QUIET:
            self.connection.settimeout(left)
        try:
            count = self.connection.recv_into(memoryview(buffer)[:self.most])
        finally:
            if left < QUIET:
                self.connection.settimeout(QUIET)   # for the answer
        self.most -= count
        return count


class Patient:
    """For a handler: its requests come through a ``Line``."""

    def setup(self):
        super().setup()
        self.connection.settimeout(QUIET)
        self.line = Line(self.connection)
        self.rfile = io.BufferedReader(self.line, BUFFER)

    def expect(self, size):
        """The content follows. The larger it is, the longer it may take."""
        self.line.expect(size, QUIET + size / SLOWEST)


class Calm:
    """For a server: whoever comes when it is full is sent away at once."""

    def __init__(self, *words, **more):
        self._guests, self._door = {}, threading.Lock()
        super().__init__(*words, **more)

    def process_request(self, request, client):
        with self._door:
            here = self._guests.get(client[0], 0)
            full = here >= EACH or sum(self._guests.values()) >= TOGETHER
            if not full:
                self._guests[client[0]] = here + 1
        if full:
            self.shutdown_request(request)
            return
        try:
            super().process_request(request, client)
        except RuntimeError:    # the system has no room for another thread
            self._left(client)
            self.shutdown_request(request)

    def process_request_thread(self, request, client):
        try:
            super().process_request_thread(request, client)
        finally:
            self._left(client)

    def _left(self, client):
        with self._door:
            self._guests[client[0]] -= 1
            if not self._guests[client[0]]:
                del self._guests[client[0]]
