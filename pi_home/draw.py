"""Draws images, round plates and text with OpenGL ES 2, in one coordinate system of 1280 x 720.

Every call adds a quad to one buffer. Quads that follow each other with the same
image share a draw call, and everything goes to the graphics chip at the end.
"""

from collections import OrderedDict
import ctypes as C
import functools
import logging
from pathlib import Path
import struct

import numpy as np
import pygame

from . import gl as G

log = logging.getLogger(__name__)

W, H = 1280, 720
ASSETS = Path(__file__).resolve().parent / "assets"
MOST = 2000             # quads in a frame
_QUAD = struct.Struct("<" + "4f4B" * 4)
_VERTEX = """
attribute vec2 a_pos; attribute vec2 a_uv; attribute vec4 a_rgba; varying vec2 uv; varying vec4 rgba;
void main() { uv = a_uv; rgba = a_rgba; gl_Position = vec4(a_pos.x / 640.0 - 1.0, 1.0 - a_pos.y / 360.0, 0.0, 1.0); }
"""
_FRAGMENT = """
precision mediump float; varying vec2 uv; varying vec4 rgba; uniform sampler2D t0;
void main() { gl_FragColor = texture2D(t0, uv) * rgba; }
"""


def covers(word):
    """How much of each pixel the letters cover, from 0 to 255. array_alpha of pygame takes ten times as long, and a new page has many words at once."""
    try:
        return pygame.surfarray.pixels_alpha(word).T.copy()
    except ValueError:      # without an alpha of its own
        return pygame.surfarray.array_alpha(word).T


class Image:
    """A picture on the graphics chip."""

    def __init__(self, gl, pixels, *, smooth=True):
        """``pixels``: premultiplied RGBA, or (height, width) of white with this opacity."""
        if pixels.ndim == 2:
            pixels = (np.ascontiguousarray(pixels, np.uint32) * 0x01010101).view(np.uint8).reshape(*pixels.shape, 4)     # the same in all four
        pixels = np.ascontiguousarray(pixels, np.uint8)
        self.height, self.width = pixels.shape[:2]
        self.name = gl.one(gl.glGenTextures)
        gl.glBindTexture(G.TEXTURE_2D, self.name)
        for key, value in ((G.MIN_FILTER, G.LINEAR_MIPMAP_NEAREST if smooth else G.NEAREST), (G.MAG_FILTER, G.LINEAR if smooth else G.NEAREST),
                           (G.WRAP_S, G.CLAMP), (G.WRAP_T, G.CLAMP)):
            gl.glTexParameteri(G.TEXTURE_2D, key, value)
        gl.glTexImage2D(G.TEXTURE_2D, 0, G.RGBA, self.width, self.height, 0, G.RGBA, G.UNSIGNED_BYTE, pixels.ctypes.data_as(C.c_void_p))
        if smooth:
            gl.glGenerateMipmap(G.TEXTURE_2D)


def far(width, height, box_w, box_h, radius):
    """How far every pixel of an image is from the edge of a box with round corners in its middle. Negative inside."""
    x, y = (np.abs(np.arange(size, dtype=np.float32) + 0.5 - size / 2) - box / 2 + radius for size, box in ((width, box_w), (height, box_h)))
    y = y[:, None]
    return np.hypot(np.maximum(x, 0), np.maximum(y, 0)) + np.minimum(np.maximum(x, y), 0) - radius


@functools.lru_cache(maxsize=1)         # it takes longer than everything else about a cover, and all of them have the same one
def _corners(size, share):
    return np.clip(0.5 - far(size, size, size - 1, size - 1, size * share), 0, 1)[:, :, None]


def rounded(pixels, share):
    """A square RGB picture with round corners. ``share`` is their radius as a share of its width."""
    alpha = _corners(len(pixels), share)
    return np.dstack((pixels * alpha, alpha * 255)).astype(np.uint8)


class Pen:
    """Owns the window. ``begin``, any number of drawings, ``finish``."""

    def __init__(self, *, hidden=False):
        self.gl = gl = G.open_context(W, H, hidden=hidden)
        log.info("renderer: %s", gl.glGetString(G.RENDERER).decode(errors="replace"))
        self._main = self.program(_VERTEX, _FRAGMENT, (b"a_pos", b"a_uv", b"a_rgba"))
        self.resume()
        self._quads, self._used, self._runs = bytearray(MOST * _QUAD.size), 0, []
        self._vertices, order = gl.one(gl.glGenBuffers), np.arange(MOST)[:, None] * 4 + np.array([0, 1, 2, 2, 1, 3])
        order = np.ascontiguousarray(order.astype(np.uint16).ravel())
        gl.glBindBuffer(G.ELEMENT_ARRAY_BUFFER, gl.one(gl.glGenBuffers))
        gl.glBufferData(G.ELEMENT_ARRAY_BUFFER, order.nbytes, order.ctypes.data_as(C.c_void_p), G.STATIC_DRAW)
        gl.glPixelStorei(G.UNPACK_ALIGNMENT, 1)
        gl.glPixelStorei(G.PACK_ALIGNMENT, 1)
        gl.glEnable(G.BLEND)
        gl.glBlendFunc(G.ONE, G.ONE_MINUS_SRC_ALPHA)
        pygame.font.init()
        self._fonts, self._words, self._rings, self._broken = {}, OrderedDict(), {}, {}
        self._ringed, self._before, self.same = [], None, False      # same: whether the last picture was the one before it, apart from the colors that wander around what is chosen
        self._white = self.image(np.full((4, 4), 255, np.uint8))
        self._disc = self.image((np.clip(0.5 - far(128, 128, 126, 126, 63), 0, 1) * 255).astype(np.uint8))

    def program(self, vertex, fragment, inputs):
        gl, program = self.gl, self.gl.glCreateProgram()
        for kind, source in (G.VERTEX_SHADER, vertex), (G.FRAGMENT_SHADER, fragment):
            shader = gl.glCreateShader(kind)
            gl.glShaderSource(shader, 1, C.byref(C.c_char_p(source.strip().encode())), None)
            gl.glCompileShader(shader)
            gl.glAttachShader(program, shader)
        for index, name in enumerate(inputs):
            gl.glBindAttribLocation(program, index, name)
        gl.glLinkProgram(program)
        good = C.c_int()
        gl.glGetProgramiv(program, G.LINK_STATUS, C.byref(good))
        if not good.value:
            raise G.GLError("the shader cannot be built")
        return program

    def resume(self):
        """Somebody else has drawn. From now on the pen does it again."""
        self.gl.glUseProgram(self._main)

    def image(self, pixels, **options):
        return Image(self.gl, pixels, **options)

    def forget(self, image):
        self.gl.glDeleteTextures(1, C.byref(C.c_uint(image.name)))

    # -- a frame ---------------------------------------------------------------------
    def begin(self, color):
        self._used, self._runs, self._ringed, self._ground = 0, [], [], color
        self.gl.glClearColor(*(c / 255 for c in color), 1.0)
        self.gl.glClear(G.COLOR_BUFFER_BIT)

    def _add(self, image, x0, y0, x1, y1, colors, u0=0.0, v0=0.0, u1=1.0, v1=1.0):
        if self._used == MOST:
            return
        a, b, c, d = colors
        _QUAD.pack_into(self._quads, self._used * _QUAD.size, x0, y0, u0, v0, *a, x1, y0, u1, v0, *b, x0, y1, u0, v1, *c, x1, y1, u1, v1, *d)
        if self._runs and self._runs[-1][0] == image.name:
            self._runs[-1][2] += 1
        else:
            self._runs.append([image.name, self._used, 1])
        self._used += 1

    def _flush(self):
        gl = self.gl
        gl.glViewport(0, 0, *pygame.display.get_window_size())
        gl.glBindBuffer(G.ARRAY_BUFFER, self._vertices)
        gl.glBufferData(G.ARRAY_BUFFER, self._used * _QUAD.size, (C.c_char * len(self._quads)).from_buffer(self._quads), G.STREAM_DRAW)
        for index, (count, kind, normal, start) in enumerate(((2, G.FLOAT, 0, None), (2, G.FLOAT, 0, 8), (4, G.UNSIGNED_BYTE, 1, 16))):
            gl.glEnableVertexAttribArray(index)
            gl.glVertexAttribPointer(index, count, kind, normal, 20, start)
        for name, first, count in self._runs:
            gl.glBindTexture(G.TEXTURE_2D, name)
            gl.glDrawElements(G.TRIANGLES, count * 6, G.UNSIGNED_SHORT, first * 12)
        self._used, self._runs = 0, []

    def finish(self):
        self._compare()
        self._flush()
        pygame.display.flip()

    def _compare(self):
        """See ``same``. It looks at the finished picture, so whoever adds something that moves need not think of this."""
        size, seen = _QUAD.size, bytearray(memoryview(self._quads)[:self._used * _QUAD.size])
        for number, _ in self._ringed:
            seen[number * size:(number + 1) * size] = bytes(size)
        now = seen, self._runs, self._ringed, self._ground
        self.same, self._before = now == self._before, now

    def screenshot(self):
        """The frame so far, as RGB, before ``finish``."""
        self._flush()
        width, height = pygame.display.get_window_size()
        pixels = np.zeros((height, width, 4), np.uint8)
        self.gl.glReadPixels(0, 0, width, height, G.RGBA, G.UNSIGNED_BYTE, pixels.ctypes.data_as(C.c_void_p))
        return pixels[::-1, :, :3].copy()

    # -- drawings ----------------------------------------------------------------------
    @staticmethod
    def _tint(color, alpha):
        a = max(0.0, min(1.0, alpha))
        return *(int(c * a) for c in color), int(255 * a)

    def draw(self, image, x, y, w, h, *, color=(255, 255, 255), alpha=1.0):
        """Draw an image around its center."""
        self._add(image, x - w / 2, y - h / 2, x + w / 2, y + h / 2, (self._tint(color, alpha),) * 4)

    def rect(self, x, y, w, h, color, alpha=1.0):
        """Fill an area. x and y are its upper left corner."""
        self._add(self._white, x, y, x + w, y + h, (self._tint(color, alpha),) * 4)

    def plate(self, x, y, w, h, radius, color, alpha=1.0):
        """Fill a box with round corners around its center."""
        tint, r = (self._tint(color, alpha),) * 4, min(radius, w / 2, h / 2)
        xs, ys, at = (x - w / 2, x - w / 2 + r, x + w / 2 - r, x + w / 2), (y - h / 2, y - h / 2 + r, y + h / 2 - r, y + h / 2), (0.0, 0.5, 0.5, 1.0)
        for row in range(3):
            for column in range(3):
                if xs[column + 1] > xs[column] and ys[row + 1] > ys[row]:
                    self._add(self._disc, xs[column], ys[row], xs[column + 1], ys[row + 1], tint, at[column], at[row], at[column + 1], at[row + 1])

    def ring(self, x, y, w, h, radius, colors, alpha=1.0, thick=6.0, glow=14.0):
        """A frame around a box, with a color for each corner."""
        key = round(w), round(h), round(radius), thick, glow
        image = self._rings.get(key)
        if image is None:
            much = int(glow + thick) + 2
            wide, high = key[0] + 2 * much, key[1] + 2 * much
            out = far(wide, high, w, h, radius)[:(high + 1) // 2, :(wide + 1) // 2]     # a quarter. The others are its mirror images
            line = np.clip(out + 0.5, 0, 1) * np.clip(thick + 0.5 - out, 0, 1)
            shine = np.clip(out + 0.5, 0, 1) * np.exp(-np.maximum(out - thick, 0) / glow * 3) * 0.45 * np.clip((much - out) / 4, 0, 1)
            part = (np.maximum(line, shine) * 255).astype(np.uint8)
            part = np.vstack((part, part[:high // 2][::-1]))
            image = self._rings[key] = self.image(np.hstack((part, part[:, :wide // 2][:, ::-1])))
        self._ringed.append((self._used, (key, x, y, alpha)))
        self._add(image, x - image.width / 2, y - image.height / 2, x + image.width / 2, y + image.height / 2, [self._tint(color, alpha) for color in colors])

    # -- text ----------------------------------------------------------------------------
    def _font(self, size, bold):
        if (size, bold) not in self._fonts:
            self._fonts[size, bold] = pygame.font.Font(str(ASSETS / f"MPLUS1p-{'Bold' if bold else 'Medium'}.ttf"), size)
        return self._fonts[size, bold]

    def lines(self, text, size, width, *, bold=False, most=99):
        """Break a text into lines that are not wider than this. If there are more than ``most``, the last one ends with dots."""
        key = text, size, width, bold, most
        if key not in self._broken:
            font, found = self._font(size, bold), [""]
            for word in text.split():
                longer = f"{found[-1]} {word}".strip()
                if font.size(longer)[0] <= width or not found[-1]:
                    found[-1] = longer
                else:
                    found.append(word)
            if len(found) > most:
                last = found[most - 1].split()
                while len(last) > 1 and font.size(" ".join(last) + "\N{HORIZONTAL ELLIPSIS}")[0] > width:
                    last.pop()
                found = [*found[:most - 1], " ".join(last) + "\N{HORIZONTAL ELLIPSIS}"]
            if len(self._broken) > 60:
                self._broken.clear()
            self._broken[key] = found if text.strip() else []
        return self._broken[key]

    def _word(self, text, size, bold):
        key = text, size, bold
        image = self._words.get(key)
        if image is None:
            word = self._font(size, bold).render(text, True, (255, 255, 255))
            alpha = np.zeros((word.get_height() + 2, word.get_width() + 2), np.uint8)
            alpha[1:-1, 1:-1] = covers(word)
            image = self._words[key] = self.image(alpha)
            if len(self._words) > 80:
                _, old = self._words.popitem(last=False)
                self.gl.glDeleteTextures(1, C.byref(C.c_uint(old.name)))
        else:
            self._words.move_to_end(key)
        return image

    def width(self, text, size, *, bold=False):
        return self._word(text, size, bold).width if text else 0

    def text(self, text, x, y, size, color, *, align=0.5, bold=False, alpha=1.0, fit=None):
        """Draw text around y. ``align`` 0 puts its left edge at x, 1 its right edge. ``fit`` is the most it may be wide."""
        if not text or alpha <= 0:
            return
        image = self._word(text, size, bold)
        scale = min(1.0, fit / image.width) if fit else 1.0
        w, h = image.width * scale, image.height * scale
        # On whole pixels, so that the letters stay sharp.
        left, top = round(x - w * align), round(y - h / 2)
        self._add(image, left, top, left + w, top + h, (self._tint(color, alpha),) * 4)

    def close(self):
        """Give the display back, so that another program can have it."""
        pygame.font.quit()
        pygame.display.quit()
