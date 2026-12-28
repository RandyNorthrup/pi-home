"""Phones that may come back."""

import os

from pi_home.phones import MOST, Phones


def test_a_phone_is_known_also_after_a_restart(tmp_path):
    file = tmp_path / "phones.json"
    Phones(file).keep("KEY", "iPhone")
    again = Phones(file)
    assert "KEY" in again and "OTHER" not in again and again.names == ("iPhone",)
    assert os.name == "nt" or file.stat().st_mode & 0o777 == 0o600, "nobody else may read it"
    again.forget("KEY")
    assert "KEY" not in Phones(file)


def test_forgetting_all_ends_the_address_for_programs_too(tmp_path):
    phones = Phones(tmp_path / "phones.json")
    assert not phones.opens("") and not phones.opens(None)
    link = phones.link("KEY")
    assert phones.link("KEY") == link and phones.opens(link) == "KEY" and phones.opens(link[:-1]) is None and Phones(phones.path).opens(link) == "KEY"
    phones.keep("KEY", "Mac")
    phones.forget()
    assert not len(phones) and phones.opens(link) is None and phones.link("KEY") != link


def test_the_address_for_programs_goes_with_its_phone(tmp_path):
    phones = Phones(tmp_path / "phones.json")
    own, other = phones.link("KEY"), phones.link("OTHER")
    phones.forget("KEY")
    assert own != other and phones.opens(own) is None and phones.opens(other) == "OTHER"
    for number in range(MOST):
        phones.link(str(number))
    assert phones.opens(other) is None, "only so many are kept"


def test_the_one_address_of_the_versions_before_stays_good(tmp_path):
    (tmp_path / "phones.json").write_text('{"phones": {"KEY": ["Mac", 1]}, "link": "secret"}')
    phones = Phones(tmp_path / "phones.json")
    assert phones.opens("secret") is not None and "KEY" in phones
    phones.forget("KEY")
    assert Phones(phones.path).opens("secret") is not None
    phones.forget()
    assert Phones(phones.path).opens("secret") is None


def test_only_so_many_are_remembered(tmp_path):
    phones = Phones(tmp_path / "phones.json")
    for number in range(MOST + 3):
        phones.keep(str(number), "")
    assert len(phones) == MOST and "2" not in phones and "3" in phones


def test_a_broken_file_is_no_reason_to_stop(tmp_path):
    (tmp_path / "phones.json").write_text('{"phones": 3}')
    phones = Phones(tmp_path / "phones.json")
    phones.keep("KEY", "PC")
    assert "KEY" in Phones(phones.path)
