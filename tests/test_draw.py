"""The letters, as fast as they can be."""

import numpy as np
import pygame
import pytest

from pi_home import draw


@pytest.mark.parametrize("text", ["Radio Paradise", "\u00c4gypt, 7", " ", "i", ""])
def test_words_look_as_pygame_has_them(text):
    pygame.font.init()
    word = pygame.font.Font(None, 31).render(text, True, (255, 255, 255))
    assert np.array_equal(draw.covers(word), pygame.surfarray.array_alpha(word).T)
