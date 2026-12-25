"""The scenes of the screen saver."""

import numpy as np
import pytest

from pi_home import saver
from pi_home.saver import EACH, SCENES, Saver
from test_screen import show  # noqa: F401


@pytest.mark.parametrize("name", SCENES)
def test_a_scene_moves_in_the_dark(show, name):  # noqa: F811
    pen = show().pen
    one = Saver(pen, 1)
    one.order = [name]

    def look(seconds, light=1.0):
        pen.begin((0, 0, 0))
        one.draw(seconds, light)
        seen = pen.screenshot().astype(int)
        assert pen.gl.glGetError() == 0
        pen.finish()
        return seen

    pictures = [look(10 + number * 9) for number in range(8)]
    for seen in pictures:
        assert seen.max() > 60 and seen.mean() < 25 and (seen.max(2) < 12).mean() > 0.4, "light, but most of it is black"
    for one_, next_ in zip(pictures, pictures[1:], strict=False):
        assert np.abs(one_ - next_).max() > 40, "it moves"
    assert np.min(pictures, axis=0).max() < 90, "nothing bright stays in its place"
    assert look(0.0).max() == 0 and look(EACH - 0.01).max() < 5 and look(10, 0.0).max() == 0, "it comes from the dark and goes there"


def test_every_scene_has_its_turn_and_the_pen_can_go_on(show):  # noqa: F811
    screen = show()
    one = Saver(screen.pen, 7)
    assert sorted(one.order) == sorted(SCENES)
    before = screen.pen.screenshot()
    for number in range(4):
        screen.pen.begin((0, 0, 0))
        one.draw(number * EACH + 20)
        screen.pen.finish()
    assert len(one.programs) == len(SCENES) and len({id(Saver(screen.pen, seed).order[0]) for seed in range(20)}) > 1
    screen.frame(1 / 60)
    assert np.abs(screen.pen.screenshot().astype(int) - before).mean() < 3, "the home screen looks as before"


def test_no_covers_and_no_names(show, monkeypatch):  # noqa: F811
    screen = show()
    screen.pads.idle = 3 * 60 + 40
    said = []
    monkeypatch.setattr(screen.pen, "text", lambda text, *_, **__: said.append(text))
    monkeypatch.setattr(screen.pen, "draw", lambda *_, **__: said.append("a picture"))
    screen.known_time = lambda: (16, 48)
    screen.frame(1 / 60)
    assert said == ["4:48 PM"] and saver.FADE < EACH / 4
