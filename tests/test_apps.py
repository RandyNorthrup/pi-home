"""Finding apps, and remembering settings."""

import json

import pytest

from pi_home import apps
from pi_home.settings import Settings


def test_every_folder_with_a_description_is_an_app(install, tmp_path):
    (install("Motion Studio", about="Visuals", cover="cover.jpg") / "cover.jpg").write_bytes(b"x")
    install("arcade", environment={"A": "b"}, handover=True, packages=["python3-av", "libc++1"])
    (tmp_path / "apps" / "something else").mkdir()
    arcade, studio = apps.find()
    assert (arcade.id, arcade.name, arcade.environment, arcade.cover) == ("arcade", "arcade", {"A": "b"}, None)
    assert arcade.handover and arcade.packages == ("python3-av", "libc++1") and not studio.handover and not studio.packages
    assert (studio.id, studio.about, studio.cover) == ("motion-studio", "Visuals", (studio.folder / "cover.jpg").resolve())


@pytest.mark.parametrize("facts", [
    "[]", "{", '{"command": ["a"]}', '{"name": " ", "command": ["a"]}', '{"name": "a"}', '{"name": "a", "command": "rm"}', '{"name": "a", "command": []}',
    '{"name": "a", "command": [1]}', '{"name": "a", "command": ["a"], "environment": {"b": 1}}', '{"name": "a", "command": ["a"], "environment": []}',
    '{"name": "a", "command": ["a"], "packages": "vim"}', '{"name": "a", "command": ["a"], "packages": ["-y"]}', '{"name": "a", "command": ["a"], "packages": ["a; reboot"]}',
    '{"name": "a", "command": ["a"], "packages": ["mount-"]}', '{"name": "\\u0000", "command": ["a"]}', '{"name": "a", "command": ["a\\u0000"]}', '{"name": "a", "command": ["a"], "environment": {"b": "\\u0000"}}',
    '{"name": "a", "command": ["a"], "environment": {"b=c": "d"}}',
])
def test_a_damaged_description_leaves_the_others_alone(install, tmp_path, facts):
    install("fine")
    (tmp_path / "apps" / "bad").mkdir()
    (tmp_path / "apps" / "bad" / "pi-home.json").write_text(facts, encoding="utf-8")
    assert [app.name for app in apps.find()] == ["fine"]


def test_a_description_without_an_end(install):
    install("fine")
    (install("bad") / "pi-home.json").write_text("[" * 100_000)
    assert [app.name for app in apps.find()] == ["fine"]


def test_texts_can_be_drawn(install):
    install("strange", about="one\0 two\n\ud800three\x07", data=[".strange.json", ".config/strange", ".local/share/strange_app"])
    install("Two Words", data=[".two-words", ".cache/words_two/pictures"])
    assert [(app.name, app.about) for app in apps.find()] == [("strange", "one two three"), ("Two Words", "")]


def test_a_picture_comes_from_the_folder_of_the_app(install, tmp_path):
    (tmp_path / "secret.jpg").write_bytes(b"x")
    install("sly", cover="../../secret.jpg")
    install("gone", cover="nothing.jpg")
    assert [app.cover for app in apps.find()] == [None, None]


def test_settings_last_and_nonsense_is_ignored(tmp_path):
    path = tmp_path / "s.json"
    first = Settings(path)
    assert (first.theme, first.start, first.running) == ("light", "home", "")
    first.change(theme="dark", running="games")
    again = Settings(path)
    assert (again.theme, again.running) == ("dark", "games") and [file.name for file in tmp_path.glob("s.*")] == ["s.json"]
    for text in "", "[]", "3", json.dumps({"theme": "pink", "start": 7, "saver": 0}):
        path.write_text(text, encoding="utf-8")
        assert (Settings(path).theme, Settings(path).start, Settings(path).saver) == ("light", "home", 3)
