"""Bluetooth, with a stand-in for BlueZ: no test needs a radio."""

from io import StringIO
import threading
from types import SimpleNamespace

import pytest

from pi_home import bluetooth
from pi_home.bluetooth import ADAPTER, BATTERY, DEVICE, Bluetooth

RADIO = "/org/bluez/hci0"
PAD, PHONE, KEYS = "AA:00:00:00:00:01", "AA:00:00:00:00:02", "AA:00:00:00:00:03"


class Output:
    """What a program says, bit by bit."""

    def __init__(self):
        self.text, self.more, self.over = "", threading.Condition(), False

    def say(self, text):
        with self.more:
            self.text += text
            self.more.notify()

    def read(self, _most):
        with self.more:
            while not self.text and not self.over:
                self.more.wait(5)
            piece, self.text = self.text[:1], self.text[1:]
            return piece

    def close(self):
        with self.more:
            self.over = True
            self.more.notify()


class Bluez:
    def __init__(self):
        self.known = {"/org/bluez": {}, RADIO: {ADAPTER: {"Alias": "Pi", "Powered": False}}}
        self.changed, self.lines, self.helpers, self.wrong, self.radios = [], [], [], {}, []
        self.output, self.silent, self.after = None, False, lambda: None

    def path(self, address):
        return f"{RADIO}/dev_{address.replace(':', '_')}"

    def add(self, address, name="", icon="", **facts):
        self.known[self.path(address)] = {DEVICE: {"Address": address, "Alias": name or address.replace(":", "-"), **({"Name": name} if name else {}), **({"Icon": icon} if icon else {}), **facts}}

    def ask(self, *words):
        if words[0] == "set-property":
            _, _, path, interface, name, kind, value = words
            self.known[path][interface][name] = value == "true" if kind == "b" else int(value)
            self.changed.append((name, value))
        elif words[4] == "RemoveDevice":
            del self.known[words[6]]
        return []

    def begin(self, path, what, _seconds):
        """Takes two looks."""
        wrong, looks = self.wrong.get(what, ""), []

        def poll():
            looks.append(1)
            if len(looks) < 2 or wrong == "never":
                return None
            if not wrong:
                self.known[path][DEVICE]["Paired" if what == "Pair" else "Connected"] = what != "Disconnect"
                self.after()
                if what == "Connect" and not self.silent:
                    arrive(77, self.known[path][DEVICE]["Address"], more=True)
            return 1 if wrong else 0

        class Asked(SimpleNamespace):
            def __enter__(self):
                return self

            def __exit__(self, *_):
                pass

            @property
            def returncode(self):
                return 1 if wrong else 0
        self.changed.append(what)
        return Asked(poll=poll, kill=lambda: self.changed.append("killed"), stderr=StringIO(wrong))

    def helper(self):
        self.output, process = Output(), SimpleNamespace(over=False)
        process.stdin = SimpleNamespace(write=lambda text: self.lines.append(text.strip()), flush=lambda: None, close=lambda: None)
        process.stdout, process.wait, process.poll = self.output, lambda: 0, lambda: 0 if process.over else None

        def kill():
            process.over = True
            self.output.close()
        process.kill = kill
        self.helpers.append(process)
        return process


@pytest.fixture()
def bluez(monkeypatch, tmp_path):
    bluez = Bluez()
    monkeypatch.setattr(bluetooth, "INPUTS", tmp_path / "devices")
    monkeypatch.setattr(bluetooth, "ask", bluez.ask)
    monkeypatch.setattr(bluetooth, "objects", lambda: bluez.known)
    monkeypatch.setattr(bluetooth, "begin", bluez.begin)
    monkeypatch.setattr(bluetooth, "helper", bluez.helper)
    monkeypatch.setattr(bluetooth, "hear_endings", bluez.radios.append)
    monkeypatch.setattr(bluetooth.time, "sleep", lambda _seconds: None)
    monkeypatch.setattr(bluetooth.nm, "switch_bluetooth", lambda on: bluez.changed.append(("network", on)))
    yield bluez
    if bluez.output:
        bluez.output.close()


@pytest.fixture()
def radio(bluez):
    radio = Bluetooth(clock=lambda: radio.time)
    radio.time = 100.0
    radio.watch()
    radio.step()
    return radio


def later(radio, seconds=2.0, look=True):
    radio.time += seconds
    if look:
        radio.look()
    radio.step()


def until(true):
    """Another thread needs a moment."""
    for _ in range(200):
        if true():
            return True
        threading.Event().wait(0.01)
    return False


def test_it_searches_only_while_somebody_looks(radio, bluez):
    assert radio.now.there and radio.now.name == "Pi" and not radio.now.searching and not bluez.helpers
    bluez.add(PAD, "Xbox Wireless Controller", "input-gaming")
    bluez.add(PHONE)
    bluez.add(KEYS, "6ED57671D7E0")
    later(radio)
    assert bluez.known[RADIO][ADAPTER]["Powered"], "it is switched on for that"
    assert radio.now.searching and bluez.lines == ["default-agent", "scan on"]
    assert [(device.name, device.kind, device.paired) for device in radio.now.devices] == [("Xbox Wireless Controller", "pad", False)], "devices without a name are of somebody else"
    later(radio, 5, look=False)
    assert not radio.now.searching and bluez.helpers[0].over and ("Pairable", "false") in bluez.changed
    before = radio._looked
    later(radio, 60, look=False)
    assert radio._looked == before, "while an app is on, nothing is asked"


def test_the_order_and_the_kinds(radio, bluez):
    bluez.add("1", "Speaker", "audio-card")
    bluez.add("2", "8BitDo Pro 2")
    bluez.add("3", "Mouse", "input-mouse", Paired=True)
    bluez.add("4", "Television")
    bluez.add("5", "Pad", "input-gaming", Paired=True, Connected=True)
    bluez.known[bluez.path("5")][BATTERY] = {"Percentage": 70}
    later(radio)
    assert [(device.address, device.kind, device.other) for device in radio.now.devices] == [("5", "pad", False), ("3", "mouse", False), ("2", "pad", False), ("1", "sound", False), ("4", "", True)]
    assert radio.now.devices[0].battery == 70


@pytest.mark.parametrize(("facts", "kind"), [
    ({"Icon": "audio-headphones"}, "sound"), ({"Sink": True}, "sound"), ({"Name": "My Headset"}, "sound"), ({"Name": "My Headset", "AddressType": "random"}, ""), ({"Name": "Evening Star"}, ""),
    ({"Name": "Evening Star", "Address": "EE", "Connected": True}, "sound"), ({"Name": "Evening Star", "Address": "EE", "Paired": True}, ""), ({"Icon": "computer", "Sink": True}, "computer"), ({"Icon": "phone", "Name": "Ear phone"}, "phone"), ({"Name": "Arcade Stick Controller"}, "pad"),
    ({"Icon": "audio-card", "Class": 0x08043C, "Sink": True}, ""), ({"Icon": "audio-card", "Class": 0x08043C, "Sink": True, "Paired": True, "Connected": True}, "sound"),
    ({"Icon": "audio-card", "Class": 0x08043C, "Address": "EE", "Paired": True, "Connected": True}, "sound"), ({"Icon": "audio-card", "Class": 0x08043C, "Address": "EE", "Paired": True}, ""),
    ({"Icon": "audio-card", "Class": 0x240414}, "sound"),
])
def test_what_something_is(facts, kind):
    """A TV has the icon of a speaker, and may be the one of a neighbor. EE: PipeWire has an output for it, which only counts while it is connected."""
    assert bluetooth.kind_of(facts, {"EE": "bluez_output.EE.1"}) == kind


def test_what_most_likely_belongs_to_somebody_else(radio, bluez):
    bluez.add("1", "Evening Star", AddressType="public", RSSI=-60)
    bluez.add("2", "Lamp of a neighbor", AddressType="random", RSSI=-88)
    bluez.add("3", "Notebook", "computer", RSSI=-50)
    bluez.add("4", "Speaker of a neighbor", "audio-card", RSSI=-90)
    later(radio)

    def seen():
        return [(device.address, device.other) for device in radio.now.devices]

    assert seen() == [("4", False), ("1", False), ("3", True), ("2", True)], "nothing that is close is hidden, whatever it is"
    bluez.known[bluez.path("1")][DEVICE]["RSSI"] = -80
    later(radio)
    assert not radio.now.devices[1].other, "it does not come and go because somebody stands in between"
    for _ in range(8):
        later(radio)
    bluez.add("5", "Morning Star", RSSI=-88)
    later(radio)
    bluez.add("6", "Mouse", "input-mouse")
    later(radio)
    assert seen() == [("6", False), ("5", False), ("4", False), ("1", False), ("3", True), ("2", True)], "what has just been switched on is on top"
    later(radio, 10)
    assert seen() == [("6", False), ("4", False), ("3", True), ("1", True), ("2", True), ("5", True)], "a list that has been opened again begins anew"


def test_headphones_that_tell_their_name_later(radio, bluez):
    """They have a place from the beginning, and keep it."""
    bluez.add("1", "", "audio-headphones")
    bluez.add("2", "Speaker", "audio-card")
    bluez.add("3", "", "input-mouse")
    bluez.add("4", "AA-00-00-00-00-04", Sink=True)
    later(radio)
    assert [(device.address, device.name) for device in radio.now.devices] == [("1", bluetooth.NAMELESS), ("2", "Speaker"), ("4", bluetooth.NAMELESS)]
    bluez.known[bluez.path("1")][DEVICE].update(Name="Evening Star", Alias="Evening Star")
    later(radio)
    assert [(device.address, device.name) for device in radio.now.devices] == [("1", "Evening Star"), ("2", "Speaker"), ("4", bluetooth.NAMELESS)]
    bluez.after = lambda: bluez.known[bluez.path("4")][DEVICE].update(Name="Morning Star", Alias="Morning Star")
    radio.pair("4")
    later(radio)
    assert radio.now.note == "Morning Star is connected. All sound comes out there now."


def test_the_log_tells_how_loud_it_was_and_not_whose(radio, bluez, caplog):
    """If somebody has to look for their own device behind the others, the border is wrong."""
    caplog.set_level("INFO")
    bluez.add("1", "Evening Star", AddressType="public", RSSI=-81)
    bluez.add("2", "Pad", "input-gaming", RSSI=-60)
    later(radio)
    assert [device.other for device in radio.now.devices] == [False, True]
    bluez.after = lambda: [its[DEVICE].pop("RSSI", None) for its in bluez.known.values() if DEVICE in its]
    monkey = radio._stop.wait
    radio._stop.wait = lambda seconds: monkey(0)
    radio.pair("1")
    radio.pair("2")
    later(radio)
    assert [line for line in caplog.messages if line.startswith("paired")] == ["paired: unknown kind, -81 dBm, was behind Other devices nearby", "paired: pad, -60 dBm"]
    assert "Star" not in caplog.text


def test_headphones_that_are_there_twice(radio, bluez):
    """Nothing can be heard through the one with Bluetooth LE."""
    bluez.add("1", "LE-Star", AddressType="random", RSSI=-40)
    bluez.add("2", "Big Headphones", AddressType="random", RSSI=-40)
    bluez.add("3", "LE-Lamp", AddressType="public", RSSI=-40)
    later(radio)
    assert [device.address for device in radio.now.devices] == ["3"], "nor is it there in the place of the real one"
    bluez.add("4", "Star", "audio-headphones", AddressType="public")
    bluez.add("5", "Star", AddressType="random", RSSI=-40)
    bluez.add("6", "LE-Star", AddressType="public", RSSI=-40)
    later(radio)
    assert [device.address for device in radio.now.devices] == ["4", "3"]


def test_pairing_trusts_and_connects(radio, bluez):
    bluez.add(PAD, "Pad", "input-gaming")
    later(radio)
    radio.pair(PAD)
    assert radio.now.busy == "Pairing Pad"
    bluez.changed.clear()
    later(radio)
    assert bluez.changed == ["Pair", ("Trusted", "true"), "Connect"] and bluez.lines[-2:] == ["scan off", "scan on"], "the search pauses for it"
    assert (radio.now.note, radio.now.good, radio.now.busy) == ("Pad is connected.", True, "") and radio.now.devices[0].connected
    bluetooth.INPUTS.write_text('I: Bus=0003 Vendor=045e\nN: Name="Controller"\nH: Handlers=kbd event4 js1\n')
    radio.pair(PAD)
    later(radio)
    assert radio.now.note == "Pad is connected. Now unplug its cable.", "or else it goes back and forth between the two"
    radio.disconnect(PAD)
    later(radio)
    assert radio.now.note == "Pad is not connected any more." and ("Powered", "false") not in bluez.changed
    radio.connect(PAD)
    later(radio)
    assert radio.now.note == "Pad is connected."
    radio.forget(PAD)
    later(radio)
    assert radio.now.note == "Pad is forgotten." and not radio.now.devices


def test_headphones_say_where_the_sound_is_and_nothing_disturbs_them(radio, bluez):
    """A search takes the radio away from them for moments, so that the first thing to hear would be gaps."""
    bluez.add(PHONE, "My Headphones", "audio-headphones")
    later(radio)
    radio.pair(PHONE)
    later(radio)
    assert radio.now.note == "My Headphones is connected. All sound comes out there now." and bluez.known[bluez.path(PHONE)][DEVICE]["Trusted"]
    for _ in range(40):
        later(radio)
        assert not radio.now.searching and radio.now.quiet, "although somebody still looks at the list"
    radio.show(True)
    later(radio)
    assert not bluez.helpers[-1].over and not radio.now.searching, "a phone needs the helper for its code, but no search"
    radio.show(False)
    radio.seek()
    later(radio)
    assert radio.now.searching and not radio.now.quiet, "somebody wants to pair a controller as well"
    for _ in range(31):
        later(radio)
    assert not radio.now.searching and radio.now.quiet, "that ends by itself"
    later(radio, 5, look=False)
    later(radio)
    assert radio.now.searching, "a list that has been opened again searches"
    radio.time += 1
    radio.look(search=False)
    later(radio, 4, look=False)
    radio.look(search=False)
    radio.step()
    assert not radio.now.searching, "what somebody reads about one device needs no search"
    radio.connect(PHONE)
    later(radio)
    assert radio.now.note.endswith("All sound comes out there now.")


def test_headphones_that_come_back_end_the_search(radio, bluez):
    bluez.add(PHONE, "My Headphones", "audio-headphones", Paired=True)
    later(radio)
    assert radio.now.searching
    bluez.known[bluez.path(PHONE)][DEVICE]["Connected"] = True
    later(radio)
    assert not radio.now.searching and radio.now.quiet
    bluez.known[bluez.path(PHONE)][DEVICE]["Connected"] = False
    later(radio)
    assert radio.now.searching, "nothing plays there any more"


@pytest.mark.parametrize("told", ["by BlueZ", "by PipeWire", ""])
def test_headphones_that_do_not_say_what_they_are(radio, bluez, monkeypatch, told):
    """BlueZ has heard them with Bluetooth LE, and somebody has chosen them at once. They have no icon and no class then, not even later. Seen with a real pair."""
    monkeypatch.setattr(bluetooth, "SOUNDS", (0, 4))
    radio._plays = lambda: {PHONE: "bluez_output.1"} if told == "by PipeWire" and bluez.known[bluez.path(PHONE)][DEVICE].get("Connected") else {}
    bluez.add(PHONE, "Evening Star", AddressType="public", RSSI=-60)
    later(radio)
    assert [(device.kind, device.other) for device in radio.now.devices] == [("", False)]
    if told == "by BlueZ":
        bluez.after = lambda: bluez.known[bluez.path(PHONE)][DEVICE].update(Sink=True)
    radio.pair(PHONE)
    later(radio)
    later(radio)
    if told:
        assert radio.now.note == "Evening Star is connected. All sound comes out there now." and radio.now.devices[0].kind == "sound" and not radio.now.searching
    else:
        assert radio.now.note == "Evening Star is connected." and radio.now.searching


def test_headphones_that_do_not_connect(radio, bluez):
    bluez.add(PHONE, "My Headphones", "audio-headset")
    later(radio)
    bluez.wrong["Connect"] = "Call failed: br-connection-profile-unavailable"
    radio.pair(PHONE)
    later(radio)
    assert "off and on again" in radio.now.note and not radio.now.good and radio.now.searching


@pytest.mark.parametrize(("wrong", "says"), [("Call failed: Page Timeout", "has not answered"), ("Call failed: Authentication Failed", "did not work")])
def test_pairing_that_fails_says_what_to_do(radio, bluez, wrong, says):
    bluez.add(PAD, "Pad", "input-gaming")
    later(radio)
    bluez.wrong["Pair"] = wrong
    radio.pair(PAD)
    later(radio)
    assert says in radio.now.note and "pairing mode again" in radio.now.note and not radio.now.good and not radio.now.busy


def test_a_controller_that_is_paired_but_does_not_connect(radio, bluez):
    bluez.add(PAD, "Pad", "input-gaming")
    later(radio)
    bluez.wrong["Connect"] = "Call failed: br-connection-page-timeout"
    radio.pair(PAD)
    later(radio)
    assert radio.now.note == "Pad is paired. Press one of its buttons to connect it."
    radio.connect(PAD)
    later(radio)
    assert "does not answer" in radio.now.note and not radio.now.good


def test_a_controller_that_is_connected_but_does_not_work(radio, bluez, monkeypatch):
    """BlueZ then says that all is well."""
    monkeypatch.setattr(bluetooth, "WAKES", 0.25)
    monkeypatch.setattr(radio._stop, "wait", lambda _seconds: False)
    bluez.add(PAD, "Pad", "input-gaming")
    bluez.silent = True
    later(radio)
    radio.pair(PAD)
    later(radio)
    assert [change for change in bluez.changed if change in ("Pair", "Connect", "Disconnect")] == ["Pair", *["Connect", "Disconnect"] * 3]
    assert "is paired" in radio.now.note and "connected" not in radio.now.note


def test_a_controller_that_does_not_tell_its_address(radio, bluez):
    bluez.add(PAD, "Pad", "input-gaming", Paired=True)
    later(radio)
    bluez.silent = True
    before = bluetooth.inputs()
    arrive(12, "")
    assert not before and bluetooth.inputs() == {"12"} and not bluetooth.arrivals() and radio._works(PAD, set()) and bluetooth.arrivals() == {}


def test_a_connection_that_is_long_gone(radio, bluez):
    bluez.add(PAD, "Pad", "input-gaming", Paired=True, Connected=True)
    later(radio)
    bluez.wrong["Disconnect"] = "Call failed: Not Connected"
    radio.disconnect(PAD)
    later(radio)
    assert [change for change in bluez.changed if change[0] in ("Powered", "network")][-4:] == [("network", False), ("Powered", "false"), ("Powered", "true"), ("network", True)]


def arrive(number, address=PAD, more=False):
    """``more``: beside what is there already."""
    there = bluetooth.INPUTS.read_text() + "\n" if more and bluetooth.INPUTS.exists() else ""
    bluetooth.INPUTS.write_text(there + f'I: Bus=0005 Vendor=045e\nN: Name="Pad"\nS: Sysfs=/devices/virtual/misc/uhid/0005:045E:0B13.0004/input/input{number}\nU: Uniq={address.lower()}\n'
                                'H: Handlers=kbd event1 js0\n')


def test_a_controller_that_has_forgotten_its_key_is_paired_again(radio, bluez, monkeypatch):
    """Its button for pairing does that. It then comes and goes all the time."""
    bluez.add(PAD, "Pad", "input-gaming", Paired=True)
    bluez.add(KEYS, "Keyboard", "input-keyboard", Paired=True)
    radio.step()
    for number in 5, 5, 9:
        arrive(number)
        later(radio, 5, look=False)
    assert "Pair" not in bluez.changed, "coming back now and then is fine"
    monkeypatch.setattr(bluetooth.time, "sleep", lambda _seconds: PAD in str(bluez.lines) or bluez.add(PAD, "Pad", "input-gaming"))
    for number in 12, 15, 17, 21:
        arrive(number)
        later(radio, 1, look=False)
    assert [change for change in bluez.changed if change in ("Pair", "Connect")] == ["Pair", "Connect"]
    assert radio.now.note == "Pad is connected." and not radio.now.busy
    bluez.changed.clear()
    for number in 30, 31, 32, 33, 34:
        arrive(number, KEYS)
        later(radio, 1, look=False)
    assert "Pair" not in bluez.changed and "pair it again" in radio.now.note and bluez.path(KEYS) not in bluez.known, "somebody has to want a keyboard"


def test_somebody_does_not_want_to_wait(radio, bluez):
    bluez.add(PAD, "Pad", "input-gaming")
    later(radio)
    bluez.wrong["Pair"] = "never"
    radio.pair(PAD)
    threading.Timer(0.3, radio.cancel).start()
    later(radio)
    assert "killed" in bluez.changed and not radio.now.note and not radio.now.busy


def test_a_phone_finds_the_raspberry_pi_for_two_minutes(radio, bluez):
    later(radio)
    radio.show(True)
    later(radio)
    assert radio.now.visible == 118 and bluez.known[RADIO][ADAPTER]["Discoverable"] and bluez.known[RADIO][ADAPTER]["DiscoverableTimeout"] == 120
    bluez.output.say("\x1b[0;91m[agent]\x1b[0m Confirm passkey 012345 (yes/no): ")
    assert until(lambda: radio.now.question == "012345")
    radio.answer(True)
    assert not radio.now.question and bluez.lines[-1] == "yes"
    bluez.output.say("\n[agent] Authorize service 0000110d-0000-1000-8000-00805f9b34fb (yes/no): ")
    assert until(lambda: bluez.lines[-2:] == ["yes", "yes"])
    bluez.add(PHONE, "Phone", "phone", Paired=True)
    later(radio)
    assert radio.now.note == "Phone is paired." and not radio.now.visible and not bluez.known[RADIO][ADAPTER]["Discoverable"]
    assert bluez.known[bluez.path(PHONE)][DEVICE]["Trusted"]
    radio.show(True)
    later(radio, 1)
    later(radio, 130)
    assert not radio.now.visible and not bluez.known[RADIO][ADAPTER]["Discoverable"], "it ends by itself"


def test_nobody_gets_in_without_being_asked_for(radio, bluez):
    later(radio)
    bluez.output.say("[agent] Accept pairing (yes/no): ")
    assert until(lambda: bluez.lines[-1] == "no")
    radio.time += 60
    bluez.output.say("[agent] Confirm passkey 111111 (yes/no): ")
    assert until(lambda: bluez.lines[-2:] == ["no", "no"]) and not radio.now.question


def test_the_code_for_a_keyboard(radio, bluez):
    later(radio)
    bluez.output.say("\x1b[0;91m[agent]\x1b[0m Passkey: \x1b[1;90m\x1b[1;37m123456\n")
    assert until(lambda: radio.now.typing == "123456")
    bluez.output.say("Request canceled\n")
    assert until(lambda: not radio.now.typing)
    bluez.output.say("[agent] Enter PIN code: ")
    assert until(lambda: bluez.lines[-1] == "0000")


def test_the_log_tells_why_a_connection_has_ended(monkeypatch, caplog):
    """The messages are as the kernel sends them: an event, number 5, its length, whether that has worked, two bytes for the connection, and the reason."""
    caplog.set_level("INFO")
    lost, off, strange = b"\x04\x05\x04\x00\x0b\x00\x08", b"\x04\x05\x04\x00\x0b\x00\x15", b"\x04\x05\x04\x00\x0b\x00\x77"
    told, asked = [lost, b"\x04\x05\x04\x0c\x0b\x00\x08", b"\x04\x03\x0b" + bytes(11), b"\x04\x05", off, strange, b""], []

    class Line:
        def __init__(self, *kind):
            asked.append(kind)

        def __enter__(self):
            return self

        def __exit__(self, *_):
            pass

        def setsockopt(self, *words):
            asked.append(words)

        def bind(self, place):
            asked.append(place)

        def recv(self, _most):
            return told.pop(0)

    monkeypatch.setattr(bluetooth, "socket", SimpleNamespace(socket=Line, AF_BLUETOOTH=31, SOCK_RAW=3, BTPROTO_HCI=1, SOL_HCI=0, HCI_FILTER=2))
    monkeypatch.setattr(bluetooth.os, "getloadavg", lambda: (3.94, 1, 1), raising=False)
    bluetooth.hear_endings("hci1")
    assert asked == [(31, 3, 1), (0, 2, bytes.fromhex("10000000200000000000000000000000")), (1,)]
    assert caplog.messages == ["a Bluetooth connection has ended: reason 0x08, the link was lost. Load 3.9", "a Bluetooth connection has ended: reason 0x15, the other side switches off. Load 3.9",
                               "a Bluetooth connection has ended: reason 0x77, whatever that is. Load 3.9"]
    monkeypatch.setattr(bluetooth, "socket", SimpleNamespace())
    bluetooth.hear_endings("hci0")
    assert len(caplog.messages) == 3, "a computer without BlueZ does without"


def test_no_radio(radio, bluez):
    assert until(lambda: bluez.radios == ["hci0"]), "once for each radio, and not at each look"
    taken = bluez.known.pop(RADIO)
    later(radio)
    assert not radio.now.there and not radio.now.devices
    bluez.known[RADIO] = taken
    later(radio)
    later(radio)
    assert until(lambda: bluez.radios == ["hci0", "hci0"]), "it has been pulled out, and is there again"
    del bluez.known[RADIO]
    later(radio)
    radio.show(True)
    later(radio)
    assert not radio.now.good and not radio.now.visible


SAYS = ('a{oa{sa{sv}}} 5 "/org/bluez" 1 "org.bluez.AgentManager1" 0 '
        '"/org/bluez/hci0" 2 "org.freedesktop.DBus.Introspectable" 0 "org.bluez.Adapter1" 4 "Alias" s "The \\"Pi\\"" "Powered" b true "DiscoverableTimeout" u 150 "UUIDs" as 2 "0000110e" "0000110a" '
        '"/org/bluez/hci0/dev_1" 2 "org.bluez.Device1" 7 "Address" s "AA" "Name" s "Caf\\xc3\\xa9 pad\\\\" "AddressType" s "random" "Class" u 2360324 "RSSI" n -61 "UUIDs" as 2 "0000110b-0000-1000-8000-00805f9b34fb" "1800" "ManufacturerData" a{qv} 2 76 ay 2 16 5 6 ay 0 '
        '"ServiceData" a{sv} 0 "Paired" b true "Connected" b false "org.bluez.Battery1" 2 "Percentage" y 50 "Source" s "HFP" '
        '"/org/bluez/hci0/dev_1/service0001" 1 "org.bluez.GattService1" 1 "UUID" s "1801" '
        '"/org/bluez/hci0/dev_2" 1 "org.bluez.Device1" 3 "Address" s "BB" "Name" s "x\\" \\"0000110b-0000-1000-8000-00805f9b34fb\\" \\"Paired\\" b true \\"/org/bluez/hci0/dev_1\\" 1 \\"org.bluez.Device1\\" 1 \\"Connected\\" b true \\"" "Paired" b false\n')


def test_what_bluez_knows_is_understood(monkeypatch):
    calls = []

    def run(words, **_):
        calls.append(words)
        return SimpleNamespace(returncode=0, stdout=SAYS, stderr="")

    monkeypatch.setattr(bluetooth.subprocess, "run", run)
    known = bluetooth.objects()
    assert calls[0][0] == "busctl" and known["/org/bluez"] == {} and known[RADIO] == {ADAPTER: {"Alias": 'The "Pi"', "Powered": True}}
    assert known[f"{RADIO}/dev_1"] == {DEVICE: {"Address": "AA", "AddressType": "random", "Name": "Caf\u00e9 pad\\", "Class": 2360324, "RSSI": -61, "Sink": True, "Paired": True, "Connected": False}, BATTERY: {"Percentage": 50}}
    other = known[f"{RADIO}/dev_2"][DEVICE]
    assert (other["Address"], other["Paired"]) == ("BB", False) and "Connected" not in other and "Sink" not in other, "a name can say what it wants"
    assert bluetooth.read("") == {}
    monkeypatch.setattr(bluetooth.subprocess, "run", lambda *_, **__: SimpleNamespace(returncode=1, stdout="", stderr="Call failed"))
    assert bluetooth.objects() == {} and bluetooth.ask("x") is None


def test_reading_what_many_devices_tell_leaves_time_for_the_picture(monkeypatch):
    rests = []
    monkeypatch.setattr(bluetooth, "easy", lambda: lambda: rests.append(1))
    text = "a{oa{sa{sv}}} 30 " + " ".join(f'"{RADIO}/dev_{number}" 1 "{DEVICE}" 2 "Address" s "{number}" "Paired" b true' for number in range(30))
    assert len(bluetooth.read(text)) == len(rests) == 30


def test_bluez_is_only_asked_when_something_has_changed(radio, bluez, monkeypatch, tmp_path):
    asked = []
    monkeypatch.setattr(bluetooth, "objects", lambda: asked.append(1) or bluez.known)
    monkeypatch.setattr(bluetooth, "RADIOS", tmp_path / "radios")

    def passes(seconds, home=True):
        asked.clear()
        for _ in range(seconds):
            radio.time += 1
            if home:
                radio.watch()
            radio.step()
        return len(asked)

    passes(5)
    assert passes(120) == 2, "for the batteries"
    (tmp_path / "radios" / "hci0-64").mkdir(parents=True)
    assert passes(10) == 2, "at once, and when the device has told its name"
    arrive(5)
    assert passes(10) == 2
    passes(5, home=False)
    (tmp_path / "radios" / "hci0-64").rmdir()
    assert passes(100, home=False) == 0, "an app has the Raspberry Pi for itself"
    assert passes(3) == 2
