"""The console and the graphics cards, with plain files in their places."""

import contextlib
import os
import sys

import pytest

from pi_home import console


@pytest.mark.skipif(sys.platform != "linux", reason="Linux only")
def test_what_is_missing_or_does_not_understand_is_no_problem(tmp_path, monkeypatch):
    (tmp_path / "card0").touch()
    (tmp_path / "card1").mkdir()
    monkeypatch.setattr(console, "CARDS", str(tmp_path / "card*"))
    monkeypatch.setattr(console, "TTY", str(tmp_path / "tty1"))

    def held():
        links = []
        for number in os.listdir("/proc/self/fd"):
            with contextlib.suppress(OSError):
                links.append(os.readlink(f"/proc/self/fd/{number}"))
        return sorted(os.path.basename(link) for link in links if link.startswith(str(tmp_path)))

    with console.quiet():
        assert held() == ["card0"]
    (tmp_path / "tty1").touch()
    with console.quiet():
        assert held() == ["card0", "tty1"] and (tmp_path / "tty1").read_bytes().endswith(b"\033[?25l")
    assert held() == []


def test_elsewhere_it_does_nothing(monkeypatch):
    monkeypatch.setattr(console.sys, "platform", "win32")
    monkeypatch.setattr(console, "hold_cards", lambda: pytest.fail("no"))
    with console.quiet():
        pass
