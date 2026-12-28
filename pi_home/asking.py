"""Phones that want to come in, and what lets them.

There is a code on the display. But an app may have the display, or there is none. Then two
others can let a phone in, because they are inside or in front of the Raspberry Pi already:

- A phone that is in shows the code as well.
- Somebody holds a real controller, and presses its home button together with "right" for a
  moment (see button.py). Nobody sees then which phone that is. So it only counts while exactly
  one is asking, and only for a minute after it has begun to.

The other phones hear about each one that is new, and can put it out again.
"""

import logging
import threading
import time

log = logging.getLogger(__name__)

MINUTE = 60.0       # seconds after which nobody can say yes any more
GONE = 4.0          # seconds without a word until a phone does not ask any more. It asks each second
FETCH = 10.0        # seconds that a yes waits for its phone
MOST = 20           # phones that ask at the same time
NEWS = 180.0        # seconds for which the others are told about somebody new


class Asking:
    def __init__(self):
        self._lock = threading.Lock()
        self._asks, self._yes = {}, {}      # {key: [since when, last word]}, and {key: until when it may fetch it}
        self._new, self._count = {}, 0      # {number: (key, name, since when)} of those that have just come in
        self._out = {}                      # {key: when somebody has put it out}

    # -- a yes from somebody with a controller --------------------------------------------------
    def ask(self, key, *, again=False):
        """A phone asks, or still asks. Returns "yes", or for how many seconds more it can get one. Zero: it has to begin again."""
        now = time.monotonic()
        with self._lock:
            if self._yes.pop(key, 0) > now:
                return "yes"
            self._asks = {one: when for one, when in self._asks.items() if now - when[1] < GONE or one == key}
            if key not in self._asks and len(self._asks) >= MOST:
                return 0
            when = self._asks.setdefault(key, [now, now])
            when[0], when[1] = now if again else when[0], now
            return max(0, round(MINUTE - (now - when[0])))

    def _waiting(self):
        now = time.monotonic()
        return [key for key, (since, last) in self._asks.items() if now - last < GONE and now - since < MINUTE]

    @property
    def waiting(self):
        """How many phones ask right now."""
        with self._lock:
            return len(self._waiting())

    def agree(self):
        """Somebody with a controller says yes. Whether that has let one in."""
        with self._lock:
            keys = self._waiting()
            if len(keys) != 1:
                log.info("nobody came in with the controller, because %s", "several phones are asking" if keys else "no phone is asking")
                return False
            del self._asks[keys[0]]
            self._yes[keys[0]] = time.monotonic() + FETCH
        log.info("somebody has let a phone in with a controller")
        return True

    # -- who is new ----------------------------------------------------------------------------------
    def welcome(self, key, name):
        """A phone is in that nobody knew before."""
        with self._lock:
            self._asks.pop(key, None)
            if all(key != known for known, _, _ in self._new.values()):
                self._count += 1
                self._new[self._count] = key, name, time.monotonic()

    @property
    def came(self):
        """A number that grows with each of them."""
        return self._count

    def news(self, key):
        """[(number, name)] of the phones that have come after this one."""
        now = time.monotonic()
        with self._lock:
            own = next((number for number, (known, _, _) in self._new.items() if known == key), 0)
            return [(number, name) for number, (_, name, since) in self._new.items() if number > own and now - since < NEWS]

    def put_out(self, key, number):
        """``key`` does not want the phone with this number. Returns the key of that one, or None if it may not say so."""
        with self._lock:
            own = next((one for one, (known, _, _) in self._new.items() if known == key), 0)
            if number not in self._new or number <= own:
                return None
            bad = self._new.pop(number)[0]
            self._out[bad] = time.monotonic()
        log.info("a phone has put another one out")
        return bad

    def is_out(self, key, since):
        """Whether somebody has put this phone out after it has begun with something."""
        return self._out.get(key, -1.0) > since
