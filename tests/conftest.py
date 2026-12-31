"""Tests never touch the settings of the person who runs them, and look for apps only in a folder of their own."""

import json
import os
from pathlib import Path
import sys

os.environ.setdefault("SDL_AUDIODRIVER", "dummy")

import pytest

from pi_home import clean, network, packages, phones, settings, share, store, system, upload


def away(_address, _most, _tags=None):
    """Tests never leave this computer."""
    raise store.Trouble(store.OFFLINE)


@pytest.fixture(autouse=True)
def own_world(tmp_path, monkeypatch):
    (tmp_path / "home").mkdir()
    monkeypatch.setattr(Path, "home", lambda: tmp_path / "home")
    monkeypatch.setattr(store, "CACHE", tmp_path / "store")
    monkeypatch.setattr(store, "load", away)
    monkeypatch.setattr(system, "UNIT", tmp_path / "pi-home.service")     # never installs Pi Home on this computer
    monkeypatch.setattr(settings, "FILE", tmp_path / "settings.json")
    monkeypatch.setattr(phones, "FILE", tmp_path / "phones.json")
    monkeypatch.setattr(network, "HOTSPOT", tmp_path / "wifi.json")
    monkeypatch.setattr(network, "REDIRECT", tmp_path / "network.nft")
    monkeypatch.setattr(network, "_ahead", None)
    monkeypatch.setattr(share, "HELPER", tmp_path / "share")              # never shares anything of this computer
    monkeypatch.setattr(packages, "HELPER", str(tmp_path / "helper"))     # and never cleans it up
    monkeypatch.setattr(packages, "LIST", tmp_path / "packages")
    monkeypatch.setattr(packages, "STATES", tmp_path / "states")
    monkeypatch.setattr(clean, "DEBS", tmp_path / "archives")
    monkeypatch.setattr(clean, "LOGS", tmp_path / "log")
    monkeypatch.setattr(upload, "WAKE", 0.05)
    monkeypatch.delenv("PI_HOME_FILES", raising=False)
    monkeypatch.setenv("PI_HOME_APPS", str(tmp_path / "apps" / "*"))
    (tmp_path / "apps").mkdir()


@pytest.fixture()
def whole():
    """``whole()`` makes all of Pi Home without a display. Its threads end with the test: one that went on would clean up, for example, in the middle of another test."""
    from pi_home.main import Home
    homes = []

    def begin(file=None):
        homes.append(Home(settings.Settings(file) if file else settings.Settings(), port=0, hidden=True))
        return homes[-1]
    yield begin
    for home in homes:
        home.over.set()
        home.button.close()
        parts = home.store, home.storage, home.desk, home.watch, home.ahead
        for part in parts:
            part.close()
        for thread in parts[:2]:
            if thread.ident:
                thread.join(10)


@pytest.fixture()
def link():
    """Makes a link to a folder. Windows lets everybody make only its second kind."""
    def link(path, target):
        if os.name == "nt":
            import _winapi
            _winapi.CreateJunction(str(target), str(path))
        else:
            path.symlink_to(target)
    return link


@pytest.fixture()
def install(tmp_path):
    """Puts an app into place that runs some Python code."""
    def install(name, code="", **facts):
        folder = tmp_path / "apps" / name.lower().replace(" ", "-")
        folder.mkdir()
        (folder / "pi-home.json").write_text(json.dumps({"name": name, "command": [sys.executable, "-c", code], **facts}), encoding="utf-8")
        return folder
    return install
