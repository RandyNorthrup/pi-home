"""Looks after the network: joins the Wi-Fi that somebody chooses, and runs the hotspot when it is wanted.

There is always a way for a phone to reach the Raspberry Pi. In the setting
"automatic" the hotspot comes as soon as there has been no other network for
half a minute, and it leaves again only when nobody is in it. Without a display it
also comes for the first minutes after the power came, beside another network: then
it may be the only way in for a new phone. If a Wi-Fi cannot be joined, everything
is as before a moment later.

With two radios, the built-in one runs the hotspot and the other one joins the
Wi-Fi. With a single one, both share it if the chip and the channel allow that.
If the radio of the Wi-Fi is pulled out, the other one takes its place at once.

A paired phone or tablet can also come in over Bluetooth, without any Wi-Fi.
NetworkManager keeps that way open by itself, and this only tells about it.

All of this happens in one thread, so that no two changes get into each other's
way. Others read ``now`` and call ``join``, ``forget``, ``choose`` and ``look``.
"""

from collections import deque
from dataclasses import replace
import json
import logging
import os
from pathlib import Path
import threading
import time

from . import nm, presence
from .network import Now

log = logging.getLogger(__name__)

ALONE = 30.0            # seconds without another network until the hotspot comes
AT_START = 45.0         # the same after a start, while the Raspberry Pi may still be joining something
LINGER = 30.0           # seconds that the hotspot stays after it is not needed any more
CALM, EAGER = 30.0, 2.0  # seconds between two looks at everything, and while something changes
HOPE = 60.0             # seconds after which nobody waits eagerly any more
AGAIN = 20.0            # seconds until a hotspot that does not start is tried again. Doubles up to
AT_MOST = 300.0
SEARCHES = 120, 240, 480, 900   # seconds until a hotspot on the only radio pauses to look for a known Wi-Fi
DROPPED = 20.0          # the first time, if the Wi-Fi beside the hotspot has just been lost. The chip of a Raspberry Pi 3 often cannot join it again before the hotspot pauses
APART = 4.0             # seconds that hotspot and Wi-Fi may be on two channels of the same radio
ORPHAN = 60.0           # seconds after which it does not matter any more that the radio of the Wi-Fi has been pulled out
FRESH = 10.0            # seconds between two looks for Wi-Fis while somebody reads the list
PROC = Path("/proc/net/route")
SAY = {
    "password": "The password of {} is not right.", "gone": "{} is not in reach.", "address": "{} has not given this Raspberry Pi an address.",
    "slow": "{} has not answered in time.", "rights": "Pi Home may not change the network. Please run its installer again.", "other": "Joining {} did not work.",
}
ONE = "This Raspberry Pi can only do one at a time: hotspot or Wi-Fi."
CLOSED = "{} uses a channel that is closed for hotspots: only one at a time works."


def file_for_apps():
    """Where apps find the state of the network. Only the user of Pi Home can read it, because the password of the hotspot is in it."""
    return Path(os.environ.get("RUNTIME_DIRECTORY") or Path.home() / ".cache") / "pi_home_network.json"


class Keeper(threading.Thread):
    """``is_new``: whether the Raspberry Pi has just got power and has no display. ``is_watched``: whether somebody sees its picture over the network."""

    def __init__(self, settings, *, clock=time.monotonic, is_new=presence.is_new, is_watched=lambda: False):
        super().__init__(daemon=True, name="network")
        self.settings, self.now, self.file = settings, Now(), file_for_apps()
        self._clock, self._began = clock, clock()
        self._is_new, self._is_watched, self._greeted = is_new, is_watched, False      # greeted: the hotspot has come beside another network. Once is enough
        self._orders, self._wake, self._over = deque(), threading.Event(), False
        self._devices, self._saved, self._own, self._places = [], [], None, []
        self._print, self._looked, self._seen = None, -1e9, -1e9        # of everything, and of the Wi-Fis in the air
        self._reading = -1e9                                            # when somebody has last read the list
        self._alone = self._idle = None                                 # since when there is no other network, and since when the hotspot is not needed
        self._next, self._wait = 0.0, AGAIN                             # when a hotspot that has failed is tried again
        self._missing = False                                           # whether there is no radio for it
        self._search, self._searches = None, 0
        self._apart, self._compared = None, -1e9                        # since when they are, and when that has been checked
        self._both, self._limit = None, ""                              # whether one radio can do both. None: nobody knows yet
        self._guests, self._counted = 0, -1e9                           # phones in the hotspot, and when they have been counted
        self._hoping = None                                             # since when something is connecting
        self._joined = None                                             # the radio that was in a Wi-Fi last, and when
        self._told = None
        self._bridge, self._patience = clock() + AGAIN, AGAIN           # when the network over Bluetooth is started again if it is missing
        self._level = 0.0                                               # of the Wi-Fi, in dBm. It jumps, so this follows it slowly

    # -- for other threads ------------------------------------------------------------------
    def join(self, ssid, password="", *, hidden=False):
        self._order(self._join, ssid, password, hidden, busy=f"Joining {nm.readable(ssid)}")

    def forget(self, ssid):
        self._order(self._forget, ssid)

    def choose(self, how):
        """The hotspot: "automatic", "always" or "never"."""
        self.settings.change(hotspot=how)
        self._order(self._chosen)

    def look(self, *, pause=False):
        """Somebody reads the list of Wi-Fis. ``pause``: the hotspot may leave the only radio for a moment."""
        self._reading = self._clock()
        if pause:
            self._order(self._search_now, busy="Looking around")

    def _order(self, act, *words, busy=""):
        self._orders.append((act, words, busy))
        self.now = replace(self.now, busy=busy or self.now.busy, note="")
        self._wake.set()

    def close(self):
        self._over = True
        self._wake.set()

    # -- the thread ----------------------------------------------------------------------------
    def run(self):
        said = ""
        while not self._over:
            try:
                self.step()
                said = ""
            except nm.Trouble as error:
                self._print = None
                if str(error) != said:  # once is enough
                    said = str(error)
                    log.warning("NetworkManager: %s", said)
            except Exception as error:
                if repr(error) != said:
                    said = repr(error)
                    log.exception("the network could not be looked after")
            self._wake.wait(1.0)
            self._wake.clear()

    def step(self):
        """One look, and what follows from it."""
        if self._own is None:
            self._own = nm.hotspot()
            if self._own is None:
                return  # NetworkManager is not there yet
        ordered = bool(self._orders)
        while self._orders:
            act, words, busy = self._orders.popleft()
            self.now = replace(self.now, busy=busy)
            try:
                act(*words)
            finally:
                self._looked = -1e9
        if self._due() or ordered:
            self._refresh()
        self._tend()
        self._tend_bluetooth()
        if self._clock() - self._reading < 6 and self._clock() - self._seen > FRESH:
            self._list()
        self._publish(busy=next((busy for _, _, busy in list(self._orders) if busy), ""))

    def _due(self):
        """Files of the kernel say for free whether something has changed."""
        fresh = self._fingerprint()
        changed, self._print = fresh != self._print, fresh
        now, busy = self._clock(), any(device.busy for device in self._devices)
        self._hoping = None if not busy or changed else now if self._hoping is None else self._hoping
        since = now - self._looked
        return changed or since > CALM or busy and since > EAGER and now - (self._hoping or now) < HOPE

    @staticmethod
    def _fingerprint():
        parts = []
        for file in *sorted(nm.SYSTEM.glob("*/operstate")), PROC:
            try:
                parts.append((file.as_posix(), file.read_text(encoding="ascii")))
            except OSError:
                continue
        return parts

    def _refresh(self):
        self._devices, self._saved, self._looked = nm.devices(), nm.saved(), self._clock()
        if any(radio.state < nm.SEARCHING for radio in self._radios) and nm.wake():
            time.sleep(1.5)         # a radio needs a moment
            self._devices = nm.devices()
        client = self._client
        if client is not None and client.on:
            self._joined = client.name, self._clock()

    def _tend_bluetooth(self):
        """NetworkManager starts this network by itself, but gives up when the Bluetooth of the system starts again."""
        now = self._clock()
        if not nm.misses_bluetooth():
            self._bridge, self._patience = now + AGAIN, AGAIN
        elif now >= self._bridge:
            self._patience = min(2 * self._patience, AT_MOST)
            self._bridge = now + self._patience
            nm.switch_bluetooth(True, wait=0)

    # -- what there is ----------------------------------------------------------------------------
    @property
    def _radios(self):
        return [device for device in self._devices if device.kind == "wifi" and device.name != nm.TWIN]

    @property
    def _hot(self):
        """The radio with the hotspot, or None."""
        return next((device for device in self._devices if device.uuid == self._own["uuid"] and device.state >= 40), None)

    @property
    def _client(self):
        """The radio that is in a Wi-Fi, or None."""
        found = [radio for radio in self._radios if radio.uuid and radio.uuid != self._own["uuid"] and (radio.on or radio.busy)]
        return max(found, key=lambda radio: radio.state, default=None)

    @property
    def _linked(self):
        """Whether the Raspberry Pi is in the network of somebody. A cable to a computer without a router is none."""
        return any(device.on and (device.gateway or device.kind == "wifi") and device is not self._hot for device in self._devices)

    def _count(self, fresh=False):
        """How many phones are in the hotspot."""
        hot, now = self._hot, self._clock()
        if hot is None or not hot.on:
            return 0
        if fresh or now - self._counted > 5:
            self._guests, self._counted = nm.guests(hot.name), now
        return self._guests

    def _hears(self, joined):
        """How well the Wi-Fi is received, in percent and in dBm."""
        fresh = nm.level_of(joined.name) if joined is not None else 0
        if not fresh:           # then the last look at all Wi-Fis has to do
            self._level = 0.0
            return next((place.signal for place in self._places if nm.readable(place.ssid) == self._called(joined.uuid)), 50) if joined is not None else 0, 0
        self._level = self._level + (fresh - self._level) * 0.4 if self._level else fresh
        return max(0, min(100, round(2 * (self._level + 100)))), round(self._level)

    def _called(self, uuid):
        return next((known.name for known in self._saved if known.uuid == uuid), "Wi-Fi")

    # -- the hotspot --------------------------------------------------------------------------------
    def _tend(self):
        """Start or end the hotspot, if it is time for that."""
        now, hot, how, linked = self._clock(), self._hot, self.settings.hotspot, self._linked
        self._alone = None if linked else self._alone if self._alone is not None else now
        greets = how == "automatic" and self._is_new()
        if hot is not None and hot.on:
            self._wait = AGAIN
            if how == "never" or how == "automatic" and linked and not greets and not self._count():
                self._idle = now if self._idle is None else self._idle
                if how == "never" or now - self._idle >= LINGER and not self._count(fresh=True):
                    self._close()
                return
            self._idle = None
            self._look_again(hot)
            self._keep_together()
            return
        self._idle = self._search = self._apart = None
        if hot is not None or how == "never" or now < self._next:
            return
        waiting = bool(self._saved) or any(device.kind == "ethernet" and device.plugged and not device.on for device in self._devices)
        patience = (AT_START if now - self._began < AT_START + 5 else ALONE) if waiting else 3.0
        if how == "automatic" and not linked and now - self._alone < patience:
            return
        if how == "automatic" and linked:
            if not greets or self._greeted or self._disturbs and self._is_watched():
                return
            self._greeted = True
            log.info("there is no display, so the hotspot comes for the first minutes")
        if how == "always" and not linked and self._saved and self._both is not False and now - self._began < AT_START:
            return  # it is quicker to let the Wi-Fi go first
        self._open()

    @property
    def _able(self):
        """The radios that can run the hotspot, the best one first."""
        return sorted((radio for radio in self._radios if radio.can_ap and radio.state >= nm.SEARCHING), key=lambda radio: (radio.usb, radio.name))

    @property
    def _disturbs(self):
        """Whether the hotspot would interrupt the Wi-Fi for some seconds, because it needs the same radio."""
        return self._client is not None and self._client in self._able[:1]

    def _open(self):
        """Start the hotspot, where it disturbs least."""
        able = self._able
        if not able:
            if not self._missing:   # once is enough. It may be plugged in at any time, so there is no pause
                log.warning("the hotspot does not start: no radio can do that")
            self._missing = True
            return
        self._missing = False
        best = able[0]
        others = [radio for radio in self._radios if radio is not best and radio.state >= nm.SEARCHING]
        joined = best.on and best.uuid != self._own["uuid"]
        if joined and others and not any(radio.on for radio in others):
            joined = not self._move(best, others)
        elif joined and others:
            joined = False      # another radio has a Wi-Fi of its own
        if joined and self._share(best):
            return
        if joined and self.settings.hotspot != "always":
            return
        try:
            self._places = nm.look(best.name, fresh=False) or self._places  # afterwards the radio may not see them
        except nm.Trouble as error:
            log.info("no list of Wi-Fis: %s", error)
        try:
            nm.open_hotspot(best.name)
            log.info("the hotspot is on, on %s", best.name)
            self._search = None
        except nm.Trouble as error:
            self._failed(error)
        self._refresh()

    def _failed(self, error):
        self._next, self._wait = self._clock() + self._wait, min(AT_MOST, self._wait * 2)
        log.warning("the hotspot does not start: %s", error)

    def _move(self, radio, others):
        """The Wi-Fi goes to another radio, so that the built-in one is free."""
        for other in sorted(others, key=lambda other: (not other.usb, other.name)):
            try:
                nm.join(radio.uuid, other.name)
                log.info("%s is now on %s", self._called(radio.uuid), other.name)
                return True
            except nm.Trouble as error:
                log.warning("%s cannot join: %s", other.name, error)
        try:
            nm.join(radio.uuid, radio.name)
        except nm.Trouble as error:
            log.warning("%s cannot go back: %s", radio.name, error)
        return False

    def _share(self, radio):
        """The hotspot on the radio of the Wi-Fi, on the same channel. Returns whether that works."""
        if self._both is False:
            return False
        self._limit, channel = ONE, nm.channel_of(radio.name)
        try:
            if channel in nm.RADAR:
                self._limit = CLOSED.format(self._called(radio.uuid))
                raise nm.Trouble(f"channel {channel} is shared with radar")
            nm.remove_twin()
            nm.add_twin(radio.name)
            self._wait_for_twin()
            nm.open_hotspot(nm.TWIN, channel=channel or 6, mac=nm.twin_address(radio.mac))
            if not nm.is_linked(radio.name):    # the chip of a Raspberry Pi drops the Wi-Fi when the hotspot starts
                nm.join(radio.uuid, radio.name)
            log.info("the hotspot is on, beside the Wi-Fi on channel %d", channel)
            self._both, self._limit = True, ""
        except nm.Trouble as error:
            log.warning("%s cannot do both: %s", radio.name, error)
            self._both = False
            self._drop_twin()
        self._refresh()
        return self._both

    def _keep_together(self):
        """A radio has one channel. If the router has moved to another one, the Wi-Fi gets no data beside the hotspot, so both start again there."""
        hot = self._hot
        if hot is None or hot.name != nm.TWIN or self._compared == self._looked:
            return
        self._compared, now, client = self._looked, self._clock(), self._client
        channels = {nm.channel_now(client.name), nm.channel_now(hot.name)} - {0} if client is not None else ()
        if len(channels) < 2:
            self._apart = None
            return
        self._apart = now if self._apart is None else self._apart
        if now - self._apart < APART:
            self._looked = min(self._looked, now - CALM + EAGER)    # it may be a look for other Wi-Fis, so look again soon
            return
        log.info("%s has another channel now, and the hotspot follows", self._called(client.uuid))
        self._apart = None
        self._close()
        try:
            nm.join(client.uuid, client.name)
        except nm.Trouble as error:     # then the hotspot has the radio for itself, and _look_again tries it later
            log.warning("%s: %s", self._called(client.uuid), error)
        self._refresh()
        self._open()

    def _wait_for_twin(self):
        for _ in range(20):
            if any(device.name == nm.TWIN and device.state >= nm.SEARCHING for device in nm.devices()):
                return
            time.sleep(0.25)
        raise nm.Trouble("the second interface has not come")

    @staticmethod
    def _drop_twin():
        try:
            nm.remove_twin()
        except nm.Trouble as error:
            log.warning("the second interface stays: %s", error)

    def _close(self):
        try:
            nm.close_hotspot()
            log.info("the hotspot is off")
        except nm.Trouble as error:
            log.warning("the hotspot does not end: %s", error)
        self._drop_twin()
        self._idle = self._search = None
        self._refresh()

    def _look_again(self, hot):
        """On the only radio, the hotspot hides that the usual Wi-Fi is back. So it pauses now and then, if nobody is in it.

        Beside it, NetworkManager joins the Wi-Fi by itself, but gives up after a few failures. So this helps there as well."""
        now, pulled = self._clock(), self._pulled()
        if len(self._radios) > 1 or not self._saved or self._linked or self._client is not None or self.settings.hotspot == "always" and self._both is False:
            return
        if pulled:              # the Wi-Fi is still there, so phones wait some seconds for a hotspot that has both again
            log.info("the radio of the Wi-Fi is gone, and %s takes its place", hot.name)
            self._search = None
            self._search_now(back=True)
            return
        if self._search is None:
            dropped = hot.name == nm.TWIN and not self._searches
            self._search = now + (DROPPED if dropped else SEARCHES[min(self._searches, len(SEARCHES) - 1)])
        if now < self._search or self._count() or self._count(fresh=True):
            return
        self._searches, self._search = self._searches + 1, None
        self._search_now(back=True)

    def _pulled(self):
        """Whether somebody has just pulled out the radio that was in a Wi-Fi. True only once."""
        if self._joined is None or any(radio.name == self._joined[0] for radio in self._radios):
            return False
        since, self._joined = self._joined[1], None
        return self._clock() - since < ORPHAN

    def _usual(self, places=None):
        """The known Wi-Fis that are in the air."""
        names = {nm.readable(place.ssid) for place in (self._places if places is None else places)}
        return [known for known in self._saved if known.name in names]

    def _search_now(self, back=False):
        """Pause the hotspot, look around, and go on. ``back``: join a known Wi-Fi if there is one."""
        hot, there = self._hot, []
        beside = hot is not None and hot.name == nm.TWIN
        if hot is None or beside or len(self._radios) > 1:
            self._list()
            there = self._usual() if beside and back else []
            if not there:
                return              # the hotspot does not have to pause for this
        radio = self._radios[0].name if beside else hot.name
        self._close()
        found = self._places if there else ()
        for _ in range(0 if there else 3):
            found = nm.look(radio)
            there = self._usual(found)
            if there or not back:
                break
            time.sleep(1)           # the first look after a hotspot may miss some
        self._places, self._seen = found or self._places, self._clock()
        for known in there if back else ():
            try:
                nm.join(known.uuid, radio)
                self._searches = 0
                self._refresh()
                return
            except nm.Trouble as error:
                log.info("%s is there but cannot be joined: %s", known.name, error)
        self._refresh()
        self._open()

    # -- the Wi-Fi ------------------------------------------------------------------------------------------
    def _list(self):
        """Look for Wi-Fis, unless the only radio is busy."""
        self._seen = self._clock()
        radio = next((radio for radio in sorted(self._radios, key=lambda radio: not radio.usb) if radio is not self._hot and radio.state >= nm.SEARCHING), None)
        if radio is None:
            return
        if not self._places:  # what it has heard before comes at once
            self._places = nm.look(radio.name, fresh=False)
            self._publish()
        self._places = nm.look(radio.name)

    def _join(self, ssid, password, hidden):
        self._refresh()
        name, hot, client = nm.readable(ssid), self._hot, self._client
        free = sorted((radio for radio in self._radios if radio is not hot and radio.state >= nm.SEARCHING), key=lambda radio: (radio is not client, not radio.usb))
        radio = free[0] if free else hot
        if radio is None:
            self._say("There is no Wi-Fi in this Raspberry Pi.", good=False)
            return
        alone, before = radio is hot, client.uuid if client else ""
        if alone or hot is not None and hot.name == nm.TWIN:
            self._close()
            self._places = []       # the radio has not heard anything during the hotspot
        place = self._find(ssid, radio)
        known = [known.uuid for known in self._saved if known.name == name]
        fresh = ""
        try:
            if place is None and not hidden and not any(one.hidden for one in self._saved if one.name == name):
                raise nm.Trouble("It could not be found")
            if password or not known:
                fresh = nm.add(ssid, password, sae=place is not None and place.sae, hidden=hidden)
            nm.join(fresh or known[0], radio.name)
            if fresh:
                nm.prove(fresh)
                for old in known:
                    nm.forget(old)
        except nm.Trouble as error:
            log.warning("%s: %s", name, error)
            if fresh:
                nm.forget(fresh)
            self._say(SAY[error.why].format(name), good=False)
            if before:
                try:
                    nm.join(before, radio.name)
                except nm.Trouble as trouble:
                    log.warning("the Wi-Fi before cannot be joined either: %s", trouble)
            self._refresh()
            if alone:
                self._open()        # at once, so that a phone finds its way back
            return
        self._refresh()
        self._searches, words = 0, f"Connected to {name}."
        if alone and self.settings.hotspot == "always" and not self._share(next(one for one in self._radios if one.name == radio.name)):
            self.settings.change(hotspot="automatic")   # the last wish counts
            words += " " + self._limit
        self._say(words)

    def _find(self, ssid, radio):
        """A Wi-Fi in the air, or None after a few looks."""
        for tries in range(3):
            if tries:
                self._places = nm.look(radio.name) or self._places
            place = next((place for place in self._places if place.ssid == ssid), None)
            if place is not None:
                return place
        return None

    def _forget(self, ssid):
        name = nm.readable(ssid)
        for known in nm.saved():
            if known.name == name:
                nm.forget(known.uuid)
        self._say(f"{name} is forgotten.")

    def _chosen(self):
        self._next, self._wait, self._both, self._limit = 0.0, AGAIN, None if self._both is False else self._both, ""
        self._search = self._clock()    # a known Wi-Fi may come back at once
        self._say("")

    # -- for everybody who looks ---------------------------------------------------------------------------------
    def _say(self, note, good=True):
        self._publish(note=note, good=good)

    def _publish(self, **more):
        """Tell the home screen, the page and the apps how things are."""
        facts = {**self.now.__dict__, **more}
        if self._own is not None:
            cable = max((device for device in self._devices if device.kind == "ethernet"), key=lambda device: (bool(device.gateway), device.state), default=None)
            hot, client = self._hot, self._client
            joined = client if client is not None and client.on else None
            on, (signal, level) = hot is not None and hot.on, self._hears(joined)
            facts.update(
                ready=True, radios=len(self._radios), hotspot=on, guests=self._count(), ssid=self._own["ssid"], password=self._own["password"],
                cable="" if cable is None else "on" if cable.on and cable.gateway else "direct" if cable.on else "waiting" if cable.plugged else "off",
                cable_address=cable.address.split("/")[0] if cable is not None and cable.on else "",
                wifi=self._called(joined.uuid) if joined else "", wifi_address=joined.address.split("/")[0] if joined else "",
                signal=signal, level=level,
                places=tuple(place for place in self._places if place.ssid != self._own["ssid"]), known=frozenset(known.name for known in self._saved),
                can_look=hot is None or hot.name == nm.TWIN or len(self._radios) > 1, limit=self._limit if len(self._radios) == 1 else "", bluetooth=nm.bluetooth(),
            )
        self.now = Now(**facts)
        if self._own is not None:
            self._tell()

    def _tell(self):
        """The file for apps, in the form of /etc/motion_studio/wifi.json."""
        now = self.now
        facts = {
            "ssid": now.ssid, "password": now.password, "portal_url": f"http://{now.portal}", "ap_enabled": now.hotspot,
            "addresses": [f"http://{address}" for address in now.lan], "wifi": now.wifi, "bluetooth": f"http://{now.bluetooth}" if now.bluetooth else "",
        }
        if facts == self._told:
            return
        fresh = self.file.with_suffix(".new")
        try:
            self.file.parent.mkdir(parents=True, exist_ok=True)
            with open(os.open(fresh, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w", encoding="utf-8") as file:
                json.dump(facts, file)
            fresh.replace(self.file)
            self._told = facts
        except OSError as error:
            log.warning("apps cannot be told about the network: %s", error)
