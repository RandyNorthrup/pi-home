"""The sound, with somebody who speaks like PipeWire."""

import io
import json
import time

import numpy as np
import pytest

from pi_home import presence, sound
from pi_home.settings import Settings
from pi_home.sound import Now, Output, Sound, best, read

JACK, HDMI, RECORDER = "alsa_output.platform-3f00b840.mailbox.stereo-fallback", "alsa_output.platform-3f902000.hdmi.hdmi-stereo", "alsa_output.usb-TEAC_Corporation_TASCAM_DR_Series-00.analog-stereo"


def device(number, bus):
    return {"id": number, "type": "PipeWire:Interface:Device", "info": {"props": {"media.class": "Audio/Device", "device.bus": bus}}}


def output(number, of, node, nick, loud=0.512, mute=False, kind="Audio/Sink"):
    return {"id": number, "type": "PipeWire:Interface:Node", "info": {"props": {"media.class": kind, "node.name": node, "node.nick": nick, "device.id": of}, "params": {"Props": [{"mute": mute, "channelVolumes": [loud, loud]}, {"params": []}]}}}


def uses(node):
    return {"id": 38, "type": "PipeWire:Interface:Metadata", "props": {"metadata.name": "default"}, "metadata": [{"key": "default.audio.source", "value": {"name": "x"}}, {"key": "default.audio.sink", "value": {"name": node}}]}


ALL = [device(42, "internal"), device(43, "internal"), device(45, "usb"), output(64, 42, JACK, "bcm2835 Headphones"), output(65, 43, HDMI, "MAI PCM i2s-hifi-0", 0.125),
       output(67, 45, RECORDER, "TASCAM DR Series", 0.064, True), output(68, 45, "alsa_input.usb-TEAC", "TASCAM DR Series", kind="Audio/Source"), uses(RECORDER)]


@pytest.fixture()
def ear(monkeypatch):
    """Knows all outputs, and only writes down what it would tell PipeWire."""
    made = []

    def ear(changes=ALL, speakers=True):
        one = Sound(Settings(), speakers=lambda: one.tv if made else speakers)
        made.append(one)
        one.tv, one.told = speakers, []
        monkeypatch.setattr(one, "_tell", lambda *command, data=None: one.told.append(command if data is None else (command[0], len(data))))
        one._worker.start()
        one._listen(io.StringIO("".join(json.dumps(part, indent=2) + "\n" for part in (changes[:3], changes[3:]))))
        return one

    yield ear
    for one in made:
        one.close()


def chooses(node):
    return "pw-metadata", "-n", "default", "0", "default.configured.audio.sink", json.dumps({"name": node})


def soon(what):
    until = time.monotonic() + 5
    while not what() and time.monotonic() < until:
        time.sleep(0.01)
    return what()


def test_what_there_is():
    now = read({thing["id"]: thing for thing in ALL})
    assert now.outputs == (Output(HDMI, 65, "hdmi", "TV or monitor (HDMI)", 50, parts=(65,)), Output(JACK, 64, "jack", "Audio jack", 80, parts=(64,)), Output(RECORDER, 67, "usb", "TASCAM DR Series", 40, True, True, (67,)))
    assert now.current.name == "TASCAM DR Series" and read({}) == Now() and Now().current is None
    two = read({thing["id"]: thing for thing in (device(1, "usb"), output(2, 1, "alsa_output.usb-a", "Speakers"), output(3, 1, "alsa_output.usb-b", "Speakers"), output(4, 9, "auto_null", "Dummy"), output(5, 1, "bluez_output.AA", "Box"), output(6, 7, "alsa_output.platform-soc_sound", "Amp"))})
    assert [(one.kind, one.name) for one in two.outputs] == [("usb", "Speakers 1"), ("usb", "Speakers 2"), ("bluetooth", "Box"), ("board", "Amp")]


def test_a_sound_card_knows_how_loud_it_is_while_nothing_plays(ear):
    """Seen on a Raspberry Pi: the node of an output that rests says 100 percent, whatever was set."""
    resting = output(65, 43, HDMI, "MAI PCM i2s-hifi-0", 1.0)
    resting["info"]["props"]["card.profile.device"] = 1
    card = device(43, "internal")

    def route(place, way, loud, mute):
        return {"direction": way, "device": place, "props": {"mute": mute, "channelVolumes": [loud, loud], "softVolumes": [1.0, 1.0]}}

    def with_routes(*routes):
        return {**card, "info": {**card["info"], "params": {"Route": list(routes)}}}

    one = ear([with_routes(route(1, "Input", 0.001, False), route(4, "Output", 0.001, False), route(1, "Output", 0.512, True)), resting, uses(HDMI)])
    assert one.state == (80, True)
    one.press(5)
    assert soon(lambda: len(one.told) == 2) and one.told == [("wpctl", "set-volume", "65", "0.85"), ("wpctl", "set-mute", "65", "0")], "a button makes the sound audible again"
    one._aim = None
    one._take([with_routes(route(1, "Output", 0.614125, False))])
    assert one.state == (85, False), "the card tells it, the node says nothing"
    one._take([with_routes()])
    assert one.state == (100, False), "a card without that: then the node has to know"


def test_only_what_changes_is_told(ear):
    one = ear()
    said = {"id": 38, "type": "PipeWire:Interface:Metadata", "props": {"metadata.name": "default"}}
    one._take([{**said, "metadata": [{"key": "default.audio.sink", "value": {"name": HDMI}}]}])
    one._take([{**said, "metadata": [{"key": "default.configured.audio.sink", "value": {"name": HDMI}}]}])
    assert one.now.current.name == "TV or monitor (HDMI)", "it still knows, so nobody has to ask again, and the volume buttons work"
    one.press(5)
    assert one.note.startswith("Volume"), "a button for the volume does something"
    one._take([{**said, "metadata": [{"key": "default.audio.sink", "value": None}]}])
    assert one.now.current is None, "taken back"


def test_which_one_somebody_wants_to_hear():
    jack, hdmi, recorder, speakers = (Output(kind, 1, kind, kind, records=records) for kind, records in (("jack", False), ("hdmi", False), ("usb", True), ("usb", False)))
    assert best((jack, hdmi, recorder), True) == hdmi, "a TV"
    assert best((jack, hdmi, recorder), False) == jack, "a monitor without speakers, or no display at all"
    assert best((jack, hdmi, recorder, speakers), True) == speakers, "somebody has just plugged them in"
    assert best((hdmi, recorder), False) == recorder and best((), True) is None


def test_it_chooses_by_itself_and_somebody_else_may_do_that(ear):
    one = ear()
    assert soon(lambda: one.told) == [chooses(HDMI)]
    one._take([uses(HDMI)])
    assert one.now.current.kind == "hdmi" and len(one.told) == 1
    one.use(JACK)
    assert soon(lambda: len(one.told) == 2) and one.told[1] == chooses(JACK) and Settings().sound == JACK
    one._take([uses(JACK)])
    one._take([{"id": 64, "info": None}])
    assert soon(lambda: len(one.told) == 3) and one.told[2] == chooses(HDMI) and one.settings.sound == JACK, "it is gone, so another one has to do"
    one._take([uses(HDMI)])
    one._take([output(80, 42, JACK, "bcm2835 Headphones")])
    assert soon(lambda: len(one.told) == 4) and one.told[3] == chooses(JACK), "it is there again"
    one._take([uses(JACK)])
    one.use("")
    assert soon(lambda: len(one.told) == 5) and one.told[4] == chooses(HDMI)


def test_a_display_comes_and_goes(ear, monkeypatch):
    monkeypatch.setattr(sound, "LOOK", 0.05)
    one = ear(speakers=False)
    assert soon(lambda: one.told) == [chooses(JACK)]
    one._take([uses(JACK)])
    one.tv, one._asked = True, 0.0
    assert soon(lambda: len(one.told) == 2) and one.told[1] == chooses(HDMI)


def test_how_loud(ear):
    one = ear([*ALL[:-1], uses(HDMI)])
    assert one.state == (50, False)
    one.press(5)
    assert one.state == (55, False) and one.note == "Volume 55%", "at once, and not only when PipeWire has said so"
    assert soon(lambda: one.told) == [("wpctl", "set-volume", "65", "0.55")]
    one._take([output(65, 43, HDMI, "MAI PCM i2s-hifi-0", 0.167284)])   # that is 55.1 percent
    one.press(0)
    assert one.state == (55, True) and one.note == "Sound is off"
    assert soon(lambda: len(one.told) == 3) and one.told[2] == ("wpctl", "set-mute", "65", "1")
    one._take([output(65, 43, HDMI, "MAI PCM i2s-hifi-0", 0.167284, True)])
    one.step(-5)
    assert one.state == (50, False), "whoever moves the volume wants to hear something"
    assert soon(lambda: len(one.told) == 5) and one.told[4] == ("wpctl", "set-mute", "65", "0")
    for level, by, then in (98, 5, 100), (100, 5, 100), (3, -5, 0), (63, 5, 65), (63, -5, 60):
        one.put(level)
        one.step(by)
        assert one.state[0] == then
    one.test()
    assert soon(lambda: ("pw-cat", len(sound.chime())) in one.told)


def test_the_tv_and_the_jack_together(ear):
    one = ear([*ALL[:-1], uses(sound.BOTH), {**output(37, None, sound.BOTH, None, 1.0), "id": 37}])
    assert [(each.name, each.level) for each in one.now.outputs] == [("TV or monitor (HDMI)", 50), ("Audio jack", 80), ("TV and audio jack together", 80), ("TASCAM DR Series", 40)]
    assert soon(lambda: one.told) == [chooses(HDMI)], "only if somebody wants that"
    one.put(30)
    assert soon(lambda: len(one.told) == 3) and one.told[1:] == [("wpctl", "set-volume", "64", "0.30"), ("wpctl", "set-volume", "65", "0.30")], "both of them, because those are remembered"
    one._take([{"id": 64, "info": None}])
    assert sound.BOTH not in [each.node for each in one.now.outputs] and one.state == (0, False)


def test_it_does_not_wait_for_what_is_not_there(ear):
    one = ear([])
    one.press(5)
    one.mute()
    assert one.state == (0, False) and not one.there and not one.note and not one.told
    one._listen(io.StringIO("[\n{\n]\n[\n]\n"))
    assert not one.there


def test_the_test_sound_is_left_and_then_right():
    left, right = np.frombuffer(sound.chime(), "<i2").reshape(-1, 2)[: int(0.55 * sound.RATE)].T, np.frombuffer(sound.chime(), "<i2").reshape(-1, 2)[int(0.6 * sound.RATE):].T
    assert abs(left[0]).max() > 5000 and not left[1].any() and abs(right[1]).max() > 5000 and abs(right[0]).max() < 1000


def test_a_display_with_speakers(tmp_path, monkeypatch):
    monkeypatch.setattr(presence, "SCREENS", tmp_path)
    assert not presence.speakers()
    place = tmp_path / "card0-HDMI-A-1"
    place.mkdir()
    for words, there in ((b"", False), (bytes(128), False), (bytes(128) + b"\2\3\0\xf1" + bytes(124), True), (bytes(128) + b"\2\3\0\xb1" + bytes(124), False), (bytes(128) + b"\2\3", False)):
        (place / "edid").write_bytes(words)
        assert presence.speakers() == there
