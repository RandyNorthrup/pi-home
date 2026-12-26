"""Who may come in, without a network between."""

import base64
import json
import os

from nacl.public import Box, PrivateKey, PublicKey
import pytest

from pi_home.phones import Phones
from pi_home.seal import MOST, Door


class Phone:
    """The half of a page."""

    def __init__(self, door):
        self.secret, self.door = PrivateKey.generate(), door
        self.key = base64.b64encode(bytes(self.secret.public_key)).decode()
        self.count = 0

    @property
    def box(self):
        return Box(self.secret, PublicKey(base64.b64decode(self.door.public)))

    def seal(self, value):
        return base64.b64encode(bytes(self.box.encrypt(json.dumps(value).encode()))).decode()

    def enter(self, code):
        self.session = self.door.enter({"key": self.key, "sealed": self.seal({"code": code})})["session"]
        return self

    def back(self, phones):
        reply = self.door.back({"key": self.key, "sealed": self.seal({"again": True})}, phones)
        assert json.loads(self.box.decrypt(base64.b64decode(reply["sealed"]))) == {"ok": True}
        self.session, self.count = reply["session"], 0
        return self

    def say(self, **more):
        self.count += 1
        return self.door.open({"session": self.session, "sealed": self.seal({"count": self.count, "do": "look"})}, **more)


@pytest.fixture()
def phones(tmp_path):
    return Phones(tmp_path / "phones.json")


def test_a_phone_that_is_remembered_needs_no_new_code(phones):
    door = Door()
    door.show()
    phone = Phone(door).enter(door.code)
    with pytest.raises(ValueError, match="unknown page"):
        phone.back(phones)
    phones.keep(phone.say()[0].key, "iPhone")
    phone.door = Door()         # Pi Home has started again
    session, message = phone.back(phones).say(known=True)
    assert session.known and message["do"] == "look"
    phones.forget(phone.key)
    with pytest.raises(ValueError, match="unknown page"):
        phone.back(phones)


def test_it_may_look_but_not_change_the_network(phones):
    phone = Phone(Door())
    phones.keep(phone.key, "iPhone")
    phone.back(phones)
    with pytest.raises(ValueError, match="unknown page"):
        phone.say()
    with pytest.raises(ValueError, match="unknown page"):
        phone.door.read(phone.session, phone.seal({}))
    assert phone.say(known=True)


def test_nobody_comes_in_with_the_key_of_another_phone(phones):
    door = Door()
    phone, thief = Phone(door), Phone(door)
    phones.keep(phone.key, "iPhone")
    for sealed in thief.seal({"again": True}), phone.seal({"again": False}), "", None:
        with pytest.raises(ValueError, match="unknown page"):
            door.back({"key": phone.key, "sealed": sealed}, phones)
    heard = {"key": phone.key, "sealed": phone.seal({"again": True})}
    copy = door.back(heard, phones)       # somebody repeats what has been on the air
    thief.session, thief.key = copy["session"], phone.key
    with pytest.raises(ValueError, match="unknown page"):
        thief.say(known=True)


def test_one_phone_does_not_push_out_the_others(phones):
    door = Door()
    door.show()
    guest, phone = Phone(door).enter(door.code), Phone(door)
    phones.keep(phone.key, "iPhone")
    for _ in range(MOST + 5):
        phone.back(phones)
    assert guest.say() and phone.say(known=True)


def test_without_a_display_the_code_is_in_a_file(tmp_path):
    note = tmp_path / "code"
    door = Door(note)
    assert not note.exists()
    door.show()
    assert note.read_text().strip() == door.code
    assert os.name == "nt" or note.stat().st_mode & 0o777 == 0o600
    for _ in range(5):
        with pytest.raises(ValueError, match="wrong code"):
            Phone(door).enter("000000")
    assert note.read_text().strip() == door.code, "also the new one, after too many wrong ones"
    Phone(door).enter(door.code)
    assert not note.exists(), "it is good for once"
