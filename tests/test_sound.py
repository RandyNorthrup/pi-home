"""The sound, with somebody who speaks like PipeWire."""

import io
import json
import os
import math
import subprocess
import threading
import time

import numpy as np
import pytest

from pi_home import presence, sound
from pi_home.settings import Settings
from pi_home.sound import Now, Output, Sound, best, read

JACK, HDMI, RECORDER = "alsa_output.platform-3f00b840.mailbox.stereo-fallback", "alsa_output.platform-3f902000.hdmi.hdmi-stereo", "alsa_output.usb-TEAC_Corporation_TASCAM_DR_Series-00.analog-stereo"
USB = "alsa_output.usb-Some_Speakers-00.analog-stereo"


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
        one.tv, one.told, one.really = speakers, [], ""
        monkeypatch.setattr(one, "_ask", lambda: one.really)
        monkeypatch.setattr(one, "_tell", lambda *command, data=None: one.told.append(command if data is None else (command[0], len(data))))
        one._worker.start()
        one._listen(io.StringIO("".join(json.dumps(part, indent=2) + "\n" for part in (changes[:3], changes[3:]))))
        return one

    yield ear
    for one in made:
        one.close()
        one._jobs.put(lambda: None)     # wakes its thread, which would otherwise ask on into the next tests
        one._worker.join(5)
        assert not one._worker.is_alive()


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


def test_until_somebody_chooses_it_is_the_tv():
    jack, hdmi, recorder, speakers, card, both = (Output(f"{kind}{records}", 1, kind, kind, records=records) for kind, records in (("jack", False), ("hdmi", False), ("usb", True), ("usb", False), ("board", False), ("both", False)))
    everything = recorder, both, card, speakers, jack, hdmi
    assert best(everything, True) == hdmi, "whatever else is plugged in"
    for heard in False, None:
        assert best(everything, heard) == jack, "a monitor without speakers, or no display at all"
        assert best((recorder, both, hdmi, speakers), heard) == speakers and best((both, hdmi, recorder), heard) == recorder and best((both, hdmi), heard) == hdmi
    assert best((), True) is None


def test_speakers_at_usb_do_not_take_the_sound_from_the_tv(ear):
    one = ear([*ALL[:-1], uses(HDMI)])
    one._take([device(95, "usb"), output(96, 95, USB, "Speakers")])
    assert one.wanted.node == HDMI and not one.told and not one.line


@pytest.mark.parametrize("chosen", [JACK, USB, sound.BOTH])
def test_what_somebody_has_chosen_stays(ear, chosen):
    """HDMI is the default unless another output has already been chosen."""
    Settings().change(sound=chosen)     # by any version of Pi Home before this one
    everything = [*ALL[:-1], device(95, "usb"), output(96, 95, USB, "Speakers"), {**output(37, None, sound.BOTH, None, 1.0), "id": 37}]
    one = ear([*everything, uses(HDMI)])
    assert soon(lambda: one.told) == [chooses(chosen)], "after a restart"
    one._take([uses(chosen)])
    for tv in None, True, False, True:      # it is switched off and on, or another one is plugged in
        one.tv = tv
        for _ in range(3):
            one._look()
        assert one.wanted.node == chosen and len(one.told) == 1 and not one.line
    assert Settings().sound == chosen


def test_while_the_chosen_one_is_missing_the_tv_fills_in(ear):
    Settings().change(sound=USB)
    one = ear([*ALL[:-1], uses(HDMI)])
    assert one.wanted.node == HDMI and not one.told and Settings().sound == USB, "it is not plugged in yet"
    for number in 96, 97:       # each time that it comes
        one._take([device(95, "usb"), output(number, 95, USB, "Speakers")])
        assert soon(lambda: one.told[-1:] == [chooses(USB)])
        one._take([uses(USB)])
        one._take([{"id": number, "info": None}])
        assert soon(lambda: one.told[-1] == chooses(HDMI)) and Settings().sound == USB
        one._take([uses(HDMI)])


def test_a_chosen_tv_that_is_not_there_gets_no_sound(ear):
    """Linux refuses to play there. A display that says that it takes no sound is another matter: then people may know better."""
    Settings().change(sound=HDMI)
    one = ear([*ALL[:-1], uses(HDMI)], speakers=False)
    assert one.wanted.node == HDMI, "somebody knows better than the display"
    for tv, node in (None, HDMI), (None, JACK), (False, JACK), (False, HDMI), (None, HDMI), (None, JACK), (True, HDMI):      # only what it says twice counts
        one.tv = tv
        one._look()
        assert one.wanted.node == node
    assert Settings().sound == HDMI


def test_a_display_that_takes_no_sound(ear):
    """Then nobody has to guess why it is quiet."""
    one = ear([*ALL[:-1], uses(JACK)], speakers=False)
    assert one.wanted.node == JACK and one.news == one.line == "This display takes no sound. It comes out of: Audio jack"
    one.news = None
    one.use(HDMI)
    assert one.news == "This display takes no sound. Choose another output"
    one.use(JACK)
    assert one.line == one.news == "", "somebody knows what they want"
    one.use("")
    one.tv = None
    one._look()
    one._look()
    assert one.line == "The display does not say that it takes sound. It comes out of: Audio jack"
    one.tv = True
    one._look()
    assert one.wanted.node == HDMI and one.line == one.news == ""


def test_a_display_that_changes_its_picture_says_nothing_for_a_moment(ear):
    one = ear([*ALL[:-1], uses(HDMI)])
    for tv, node in (None, HDMI), (True, HDMI), (None, HDMI), (None, JACK), (True, HDMI):
        one.tv = tv
        one._look()
        assert one.wanted.node == node


def test_what_the_pages_show_and_change(ear):
    one = ear([*ALL[:-1], uses(HDMI)])
    assert one.page({}) == {"there": True, "level": 50, "line": "", "on": "TV or monitor (HDMI)", "chosen": "", "outputs": [
        {"node": HDMI, "name": "TV or monitor (HDMI)"}, {"node": JACK, "name": "Audio jack"}, {"node": RECORDER, "name": "TASCAM DR Series"}]}
    assert one.page({"output": JACK})["chosen"] == JACK == Settings().sound and soon(lambda: one.told) == [chooses(JACK)]
    for nonsense in {"output": "alsa_output.other"}, {"output": 5}, {"output": None}, {"output": ["a"]}, {"level": 900}, {"level": True}, {"test": "yes"}:
        assert one.page(nonsense)["chosen"] == JACK and one.state == (50, False) and not one.testing
    assert one.page({"output": ""})["chosen"] == "" == Settings().sound
    assert one.page({"level": 30})["level"] == 30
    one._aim = None
    one._take([output(65, 43, HDMI, "MAI PCM i2s-hifi-0", 0.125, True)])
    assert one.page({"test": True})["level"] == 0, "nobody hears anything of it"
    assert soon(lambda: ("pw-cat", len(sound.sample())) in one.told)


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


HEADPHONES, BOX = "bluez_output.AA_00_00_00_00_11.1", "bluez_output.AA_00_00_00_00_12.1"


def with_bluetooth(number, node, name, loud=0.512):
    return {**output(number, 90, node, name, loud), "id": number}


@pytest.mark.parametrize("before", ["", JACK, sound.BOTH])
def test_headphones_take_over_and_what_was_chosen_comes_back(ear, before):
    """Whether somebody has chosen something else, both the TV and the jack, or nothing at all."""
    one = ear([*ALL, {**output(37, None, sound.BOTH, None, 1.0), "id": 37}])
    one.use(before)
    usual = chooses(before or HDMI)
    assert soon(lambda: one.told[-1:] == [usual])
    one.settings.change(met=[HEADPHONES])
    one._take([uses(before or HDMI)])
    for number in 90, 91:       # each time they are switched on
        one._take([with_bluetooth(number, HEADPHONES, "My Headphones")])
        assert soon(lambda: one.told[-1] == chooses(HEADPHONES)) and one.chosen.node == HEADPHONES
        one._take([uses(HEADPHONES)])
        one._take([{"id": number, "info": None}])
        assert soon(lambda: one.told[-1] == usual) and one.settings.sound == before and (one.chosen.node if one.chosen else "") == before
        one._take([uses(before or HDMI)])
    assert not [words for words in one.told if words[0] in ("wpctl", "pw-cat")], "they have been here before, so their level is theirs and nothing chimes"


def test_somebody_may_choose_another_output_while_headphones_are_on(ear):
    one = ear()
    one.settings.change(met=[HEADPHONES, BOX], sound=JACK)
    one._take([with_bluetooth(90, HEADPHONES, "My Headphones"), uses(JACK)])
    assert soon(lambda: one.told[-1:] == [chooses(HEADPHONES)])
    one._take([uses(HEADPHONES)])
    one.use(HDMI)
    assert soon(lambda: one.told[-1] == chooses(HDMI)) and one.chosen.node == HDMI
    one._take([uses(HDMI)])
    one._take([with_bluetooth(90, HEADPHONES, "My Headphones", 0.3)])
    assert one.wanted.node == HDMI, "somebody turns them up, which does not bring the sound back"
    one.use(HEADPHONES)
    assert soon(lambda: one.told[-1] == chooses(HEADPHONES)) and one.settings.sound == HDMI, "and what comes back afterwards stays the same"
    one._take([with_bluetooth(92, BOX, "Box"), uses(HEADPHONES)])
    assert one.wanted.node == BOX, "whoever came last"
    one._take([{"id": 92, "info": None}])
    assert one.wanted.node == HEADPHONES
    one.use("")
    assert one.chosen is None and one.wanted.node == HEADPHONES, "this program chooses them as well"


def test_a_change_that_pipewire_has_told_to_somebody_else(ear, monkeypatch):
    """Or else the home screen shows the headphones that are off, and does nothing when they come back."""
    monkeypatch.setattr(sound, "SURE", 0.05)
    one = ear()
    one.settings.change(met=[HEADPHONES])
    one._take([with_bluetooth(90, HEADPHONES, "My Headphones"), uses(HEADPHONES)])
    one.really = HDMI
    one._take([{"id": 90, "info": None}])
    assert soon(lambda: one.now.on == HDMI) and one.now.current.name == "TV or monitor (HDMI)" and one._check == math.inf, "asked once, and then no more"
    one._take([with_bluetooth(91, HEADPHONES, "My Headphones")])
    assert soon(lambda: one.told[-1] == chooses(HEADPHONES))
    one.really = HEADPHONES
    assert soon(lambda: one.now.on == HEADPHONES)


@pytest.mark.parametrize(("says", "node"), [
    ("Found \"default\" metadata 45\nupdate: id:0 key:'default.audio.sink' value:'{\"name\":\"bluez_output.AA.1\"}' type:'Spa:String:JSON'\n", "bluez_output.AA.1"),
    ("", ""), ("update: id:0 key:'default.audio.sink' value:'{x}' type:'Spa'\n", ""), (None, ""),
])
def test_asking_where_the_sound_is(monkeypatch, says, node):
    def run(*_, **__):
        if says is None:
            raise FileNotFoundError("pw-metadata")
        return subprocess.CompletedProcess((), 0, says)

    monkeypatch.setattr(sound.subprocess, "run", run)
    assert Sound(Settings(), speakers=lambda: True)._ask() == node


def test_only_the_newest_choice_is_told(ear):
    """Things can take long on a busy Raspberry Pi. Whoever has switched on headphones meanwhile does not want to hear the choice from before."""
    one, wait = ear([*ALL[:-1], uses(HDMI)]), threading.Event()
    one._jobs.put(wait.wait)
    one.use(JACK)
    one.use(RECORDER)
    wait.set()
    assert soon(lambda: chooses(RECORDER) in one.told) and chooses(JACK) not in one.told


def test_no_short_program_waits_for_another_service(monkeypatch):
    """Seen in the lab: each of them asked for a higher priority, got no answer, and was only over when the time was up."""
    seen = []
    monkeypatch.setattr(sound.subprocess, "run", lambda command, *, env, **_: seen.append((command[0], env["DISABLE_RTKIT"], "PATH" in env)) or subprocess.CompletedProcess((), 0, ""))
    one = Sound(Settings(), speakers=lambda: True)
    one._ask()
    one._tell("wpctl", "set-volume", "1", "0.40")
    assert seen == [("pw-metadata", "1", True), ("wpctl", "1", True)]


def test_new_headphones_are_not_loud(ear):
    """They are close to an ear, and tell their own level a moment after they have come."""
    one = ear([*ALL[:-1], uses(HDMI)])
    softer = "wpctl", "set-volume", "90", "0.40"
    one._take([with_bluetooth(90, HEADPHONES, "My Headphones", 1.0)])
    assert soon(lambda: ("pw-cat", len(sound.chime())) in one.told)
    assert [words for words in one.told if words[0] != "pw-cat"][-2:] == [softer, chooses(HEADPHONES)], "first softer, and then the sound goes there"
    one._take([uses(HEADPHONES)])
    one._take([with_bluetooth(90, HEADPHONES, "My Headphones", 0.8)])
    assert soon(lambda: one.told[-1] == softer), "what they say themselves"
    count = len(one.told)
    one._take([with_bluetooth(90, HEADPHONES, "My Headphones", 0.064)])
    one.press(5)
    assert soon(lambda: len(one.told) == count + 1) and one.told[-1] == ("wpctl", "set-volume", "90", "0.45")
    one._take([with_bluetooth(90, HEADPHONES, "My Headphones", 0.8)])
    time.sleep(0.05)
    assert len(one.told) == count + 1 and Settings().met == [HEADPHONES], "whoever wants it louder gets that"


def test_a_display_comes_and_goes(ear, monkeypatch):
    monkeypatch.setattr(sound, "LOOK", 0.05)
    one = ear(speakers=False)
    assert soon(lambda: one.told) == [chooses(JACK)]
    one._take([uses(JACK)])
    one.tv = True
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
    assert soon(lambda: ("pw-cat", len(sound.sample())) in one.told)


def test_the_tv_and_the_jack_together(ear):
    one = ear([*ALL[:-1], uses(sound.BOTH), {**output(37, None, sound.BOTH, None, 1.0), "id": 37}])
    assert [(each.name, each.level) for each in one.now.outputs] == [("TV or monitor (HDMI)", 50), ("Audio jack", 80), ("TV and audio jack together", 80), ("TASCAM DR Series", 40)]
    assert soon(lambda: one.told) == [chooses(HDMI)], "only if somebody wants that"
    one.put(30)
    assert soon(lambda: len(one.told) == 3) and one.told[1:] == [("wpctl", "set-volume", "64", "0.30"), ("wpctl", "set-volume", "65", "0.30")], "both of them, because those are remembered"
    one._take([{"id": 64, "info": None}])
    assert sound.BOTH not in [each.node for each in one.now.outputs] and one.state == (0, False)


def test_the_two_together_are_only_made_while_somebody_uses_them(ear, monkeypatch, tmp_path):
    """As long as that output is there, PipeWire runs the jack and the TV in step, and every app pays for it."""
    monkeypatch.setattr(sound, "JOINT", tmp_path / "pi-home-both.service")
    sound.JOINT.touch()
    start, stop = (("systemctl", "--user", word, "pi-home-both.service") for word in ("start", "stop"))
    both, gone, clock = {**output(37, None, sound.BOTH, None, 1.0), "id": 37}, {"id": 37, "info": None}, [1000.0]
    monkeypatch.setattr(sound.time, "monotonic", lambda: clock[0])
    one = ear([*ALL[:-1], uses(HDMI)])

    def told(seconds=0.0):
        """What is new, after so many seconds."""
        clock[0] += seconds
        one._look()
        done = threading.Event()
        one._jobs.put(done.set)
        assert done.wait(5)
        new = one.told[:]
        one.told.clear()
        return new

    assert [each.name for each in one.now.outputs][:3] == ["TV or monitor (HDMI)", "Audio jack", "TV and audio jack together"] and told(10) == [], "people can choose it before it is there"
    one.use(sound.BOTH)
    assert told() == [start, chooses(sound.BOTH)] and told(1) == [], "it has to be there first"
    one._take([both, uses(sound.BOTH)])
    assert one.now.current.parts == (64, 65) and told(10) == [], "it stays as long as somebody uses it"
    one._take([gone, uses(HDMI)])
    assert told() == [start, chooses(sound.BOTH)], "PipeWire has started again"
    one._take([both, uses(sound.BOTH)])
    one.use(JACK)
    assert told() == [chooses(JACK)], "not yet, or there would be a gap"
    one._take([uses(JACK)])
    assert told(1) == [] and told(3) == [stop] and told(1) == [] and told(3) == [stop], "until that has worked"
    one._take([gone])
    assert told(10) == [] and sound.BOTH in [each.node for each in one.now.outputs]
    one._take([{"id": 64, "info": None}])
    assert sound.BOTH not in [each.node for each in one.now.outputs], "without the jack there is no use for it"


def test_an_output_that_has_refused_the_sound_gets_it_once_more(ear, monkeypatch):
    """Seen on a Raspberry Pi: after HDMI has refused once, PipeWire never tries it again, and whoever plays there waits for good."""
    clock = [1000.0]
    monkeypatch.setattr(sound.time, "monotonic", lambda: clock[0])
    one = ear([*ALL[:-1], uses(HDMI)])

    def told(number, node, state=None, *, looks=True):
        """What is done after the state of an output has changed, or at the next look."""
        clock[0] += 5
        if state is not None:
            thing = output(number, 43, node, "MAI PCM i2s-hifi-0")
            thing["info"]["state"] = state
            one._take([thing])
        if looks:
            one._look()
        done = threading.Event()
        one._jobs.put(done.set)
        assert done.wait(5)
        new = one.told[:]
        one.told.clear()
        return new

    def listens(node):
        return "timeout", "--preserve-status", "0.5", "pw-record", "--target", node, "-P", "{ stream.capture.sink = true }", os.devnull

    assert told(65, HDMI, "suspended") == [], "it rests because nobody plays"
    assert told(65, HDMI, "error") == [], "PipeWire lets go of it first"
    assert told(65, HDMI, "suspended", looks=False) == [listens(HDMI)], "at once"
    assert told(65, HDMI) == [listens(HDMI)] == told(65, HDMI), "and until it works"
    assert told(65, HDMI, "error") == [] and told(65, HDMI, "suspended") == [listens(HDMI)], "it has refused again"
    assert told(65, HDMI, "running") == [] == told(65, HDMI, "suspended"), "now it rests again because nobody plays"
    assert told(64, JACK, "error") == [] == told(64, JACK, "suspended"), "nobody waits for an output that is not in use"
    told(65, HDMI, "error")
    one._take([{"id": 65, "info": None}])
    one._take([uses(HDMI)])
    assert not [words for words in told(65, HDMI, "suspended") if words[0] == "timeout"], "it has gone and come again, so it is as good as new"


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


def test_the_sound_to_judge_headphones_by():
    parts = np.frombuffer(sound.sample(), "<i2").reshape(-1, 2) / 32768

    def loud(start, end):
        return [round(float(np.sqrt((parts[int(start * sound.HALF):int(end * sound.HALF), ear] ** 2).mean())), 3) for ear in (0, 1)]

    assert len(parts) == 9.6 * sound.HALF and loud(0, 0.4) == [0, 0], "headphones need a moment"
    assert loud(0.4, 1.3) == [loud(1.4, 2.3)[1], 0] and loud(0.4, 1.3)[0] > 0.05 and loud(1.4, 2.3)[0] < 0.001, "at the left, and then as loud at the right"
    both, music = loud(2.4, 3.5), loud(3.6, 9.5)
    assert both[0] == both[1] > 0.03 and min(music) > 0.05 and abs(parts).max() < 0.35 and not parts[-1].any()


def test_the_test_sound_plays_once_at_a_time_and_to_its_end(ear, monkeypatch):
    one, wait, calls = ear([*ALL[:-1], uses(HDMI)]), threading.Event(), []
    one.settings.change(met=[HEADPHONES])       # or else a chime greets them, now or a moment later
    one._take([with_bluetooth(90, HEADPHONES, "My Headphones")])
    monkeypatch.setattr(one, "_tell", lambda *command, data=None: calls.append(command) or wait.wait(5))
    one.test(one.near()["AA:00:00:00:00:11"])
    assert soon(lambda: calls) and one.testing
    one.test()
    wait.set()
    assert soon(lambda: not one.testing) and [call for call in calls if call[0] == "pw-cat"] == [("pw-cat", "--playback", "--target", HEADPHONES, "--rate", "24000", *sound.RAW, "-")]
    given, here = [], threading.get_ident()

    def run(command, timeout, **_):             # the thread of the sound looks after its output meanwhile, and asks too
        if threading.get_ident() == here:
            given.append((command[0], timeout))
        return subprocess.CompletedProcess(command, 0, "", "")

    monkeypatch.setattr(sound.subprocess, "run", run)
    Sound._tell("pw-cat", data=sound.sample())
    Sound._tell("wpctl")
    assert given == [("pw-cat", 17.6), ("wpctl", 8)]


def test_a_display_with_speakers(tmp_path, monkeypatch):
    monkeypatch.setattr(presence, "SCREENS", tmp_path)
    assert presence.speakers() is None
    place = tmp_path / "card0-HDMI-A-1"
    place.mkdir()
    more, list_with_sound = bytes(126) + b"\1\0", b"\2\3\x0b\0" + b"\x42\1\2" + b"\x23\x09\x07\x07"
    for words, there in (
        (b"", None), (bytes(128), False), (more + b"\2\3\0\xf1" + bytes(124), True), (more + b"\2\3\0\xb1" + bytes(124), False), (more + list_with_sound + bytes(117), True),
        (more + list_with_sound[:7] + bytes(121), False), (more + b"\2\3", True), (more, True), (b"\0\xff", True),
    ):
        (place / "edid").write_bytes(words)
        assert presence.speakers() is there, words
