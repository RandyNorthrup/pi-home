"""What packages of Raspberry Pi OS cost, and which ones nobody needs. apt is made up here."""

from pathlib import Path
import re
import subprocess

import pytest

from pi_home import apps, packages

INSTALL = """NOTE: This is only a simulation!
Inst libfoo1 (2.0-1 Raspbian:13/stable [armhf])
Inst libbar2 [1.0-1] (1.1-1 Raspbian:13/stable [armhf])
Inst kodi (3:21.2+dfsg-4 Raspbian:13/stable [armhf]) []
Conf libfoo1 (2.0-1 Raspbian:13/stable [armhf])
"""
SHOW = """Package: libfoo1
Version: 2.0-1
Installed-Size: 1000
Description: x
 Size: 7
Size: 300000

Package: libbar2
Version: 1.1-1
Installed-Size: 5000
Size: 2000000

Package: kodi
Version: 3:21.2+dfsg-4
Installed-Size: 100000
Size: 30000000
"""


@pytest.fixture()
def apt(monkeypatch):
    """What the programs of the system say: {the first words: the answer}."""
    answers, asked = {}, []

    def ask(*words):
        asked.append(words)
        return next((answer(*words) if callable(answer) else answer for start, answer in answers.items() if " ".join(words).startswith(start)), None)
    monkeypatch.setattr(packages, "_ask", ask)
    monkeypatch.setattr(packages, "missing", list)
    answers["asked"] = asked
    return answers


def test_what_packages_cost(apt):
    apt["apt-get -s install"], apt["apt-cache show"] = INSTALL, SHOW
    assert packages.cost(["kodi"]) == (32_300_000, 101_000 * 1024), "one that is only renewed takes no more room"
    assert apt["asked"][1] == ("apt-cache", "show", "libfoo1=2.0-1", "libbar2=1.1-1", "kodi=3:21.2+dfsg-4")
    apt["apt-cache show"] = SHOW.partition("\n\n")[0]
    assert packages.cost(["kodi"]) is None, "half of it would be a lie"
    apt["apt-get -s install"] = None
    assert packages.cost(["kodi"]) is None


def test_nothing_is_asked_if_nothing_is_missing(apt, monkeypatch):
    monkeypatch.setattr(packages, "missing", lambda _names: [])
    assert packages.cost(["kodi"]) == (0, 0) and packages.cost([]) == (0, 0) and not apt["asked"]


def test_which_packages_nobody_needs(install, monkeypatch):
    install("one", packages=["kodi", "git"])
    install("two", packages=["kodi", "libbar"])
    monkeypatch.setattr(packages, "missing", lambda names: [name for name in names if name == "gone"])
    assert packages.unneeded(apps.find()) == [], "without a list nothing goes"
    packages.LIST.write_text("kodi\nlibbar\ngit\nsamba\nold\ngone\n")
    assert packages.unneeded(apps.find()) == ["old"], "not what Pi Home itself needs, even if it was missing once"
    assert packages.unneeded(apps.find(), without="two") == ["libbar", "old"] and packages.unneeded([]) == ["kodi", "libbar", "old"]
    packages.LIST.write_bytes(b"\xff\xfe")
    assert packages.unneeded([]) == []


def test_only_what_goes_because_of_us_is_counted(apt, install):
    seen = []

    def autoremove(*words):
        text = Path(re.search(r"extended_states=(.+)", " ".join(words))[1].partition(" ")[0]).read_text(encoding="utf-8")
        seen.append(text)
        return "Remv old-kernel [1]\n" + ("Remv kodi [3]\nRemv libfoo1:armhf [2]\n" if re.search(r"Package: kodi\nArchitecture: armhf\nAuto-Installed: 1", text) else "")
    packages.STATES.write_text("Package: libfoo1\nArchitecture: armhf\nAuto-Installed: 1\n\nPackage: kodi\nArchitecture: armhf\nAuto-Installed: 0\n\n", encoding="utf-8")
    apt.update({"dpkg --print-architecture": "armhf\n", "apt-get -s -o": autoremove, "dpkg-query": "kodi 1000\nlibfoo1 24\n"})
    assert packages.going(["kodi"]) == (("kodi", "libfoo1:armhf"), 1024 * 1024)
    assert len(seen) == 2 and all("Package: libfoo1" in text for text in seen) and "Auto-Installed: 0" not in seen[1]
    assert packages.going([]) == ((), 0)
    packages.STATES.write_text("Package: libfoo1\nArchitecture: armhf\nAuto-Installed: 1\n\nPackage: samba\nArchitecture: armhf\nAuto-Installed: 1\n\nPackage: libbar\nArchitecture: armhf\nAuto-Installed: 1\n\n", encoding="utf-8")
    install("one", packages=["libbar"])
    install("two", packages=["libfoo1"])
    packages.going(["kodi"], apps.find(), without="two")
    assert all(re.findall(r"Package: (\S+)", text)[0] == "libfoo1" and "samba" not in text and "libbar" not in text for text in seen[2:]), "what Pi Home and other apps need stays, even if it came with something else"
    apt["apt-get -s -o"] = None
    assert packages.going(["kodi"]) == ((), 0), "if apt does not know, nobody does"


def test_the_helper_gets_one_of_two_words_and_nothing_else(monkeypatch):
    asked = []

    def run(command, **_options):
        asked.append(command)
        return subprocess.CompletedProcess(command, run.code, "", "E: no")
    monkeypatch.setattr(packages.subprocess, "run", run)
    run.code = 0
    assert packages.clean("clean") and asked == [["/usr/bin/sudo", "-n", packages.HELPER, "clean"]]
    run.code = 1
    assert not packages.clean("packages")
    monkeypatch.setattr(packages.subprocess, "run", lambda *_args, **_options: (_ for _ in ()).throw(FileNotFoundError()))
    assert not packages.clean("clean"), "there is no sudo here"
