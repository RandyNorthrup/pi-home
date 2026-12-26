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
        self.changed, self.lines, self.helpers, self.wrong = [], [], [], {}
        self.output = None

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
def bluez(monkeypatch):
    bluez = Bluez()
    monkeypatch.setattr(bluetooth, "ask", bluez.ask)
    monkeypatch.setattr(bluetooth, "objects", lambda: bluez.known)
    monkeypatch.setattr(bluetooth, "begin", bluez.begin)
    monkeypatch.setattr(bluetooth, "helper", bluez.helper)
    monkeypatch.setattr(bluetooth.time, "sleep", lambda _seconds: None)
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
    assert [(device.address, device.kind) for device in radio.now.devices] == [("5", "pad"), ("3", "mouse"), ("2", "pad"), ("1", "sound"), ("4", "")]
    assert radio.now.devices[0].battery == 70


def test_pairing_trusts_and_connects(radio, bluez):
    bluez.add(PAD, "Pad", "input-gaming")
    later(radio)
    radio.pair(PAD)
    assert radio.now.busy == "Pairing Pad"
    bluez.changed.clear()
    later(radio)
    assert bluez.changed == ["Pair", ("Trusted", "true"), "Connect"] and bluez.lines[-2:] == ["scan off", "scan on"], "the search pauses for it"
    assert (radio.now.note, radio.now.good, radio.now.busy) == ("Pad is connected.", True, "") and radio.now.devices[0].connected
    radio.disconnect(PAD)
    later(radio)
    radio.connect(PAD)
    later(radio)
    assert radio.now.note == "Pad is connected."
    radio.forget(PAD)
    later(radio)
    assert radio.now.note == "Pad is forgotten." and not radio.now.devices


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


def test_no_radio(radio, bluez):
    del bluez.known[RADIO]
    later(radio)
    assert not radio.now.there and not radio.now.devices
    radio.show(True)
    later(radio)
    assert not radio.now.good and not radio.now.visible


def test_the_programs_are_asked(monkeypatch):
    calls = []

    def run(words, **_):
        calls.append(words)
        return SimpleNamespace(returncode=0, stdout='{"type":"a{oa{sa{sv}}}","data":[{"/org/bluez/hci0":{"org.bluez.Adapter1":{"Alias":{"type":"s","data":"Pi"}}}}]}', stderr="")

    monkeypatch.setattr(bluetooth.subprocess, "run", run)
    assert bluetooth.objects() == {RADIO: {ADAPTER: {"Alias": "Pi"}}} and calls[0][0] == "busctl"
    monkeypatch.setattr(bluetooth.subprocess, "run", lambda *_, **__: SimpleNamespace(returncode=1, stdout="", stderr="Call failed"))
    assert bluetooth.objects() == {} and bluetooth.ask("x") is None
