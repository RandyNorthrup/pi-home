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
    link = phones.link()
    assert phones.link() == link and phones.opens(link) and not phones.opens(link[:-1]) and Phones(phones.path).opens(link)
    phones.keep("KEY", "Mac")
    phones.forget()
    assert not len(phones) and not phones.opens(link) and phones.link() != link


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
