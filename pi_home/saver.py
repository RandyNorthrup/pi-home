"""The screen saver: light that wanders over a black picture.

A bright picture that never changes is bad for projectors, above all for those with
a laser, and for displays that burn in. So most of every picture here is black, and
nothing stays in its place. The scenes take turns, each with other colors.
"""

import ctypes as C
import math
import random

from . import gl as G

EACH, FADE = 90.0, 4.0      # seconds of a scene, and of the dark between two
PALETTES = (                # low, middle and high light of a scene
    ((0.02, 0.90, 0.55), (0.05, 0.55, 0.95), (0.60, 0.15, 0.95)),
    ((0.05, 0.75, 0.95), (0.35, 0.30, 1.00), (0.95, 0.20, 0.70)),
    ((1.00, 0.45, 0.10), (0.95, 0.15, 0.40), (0.45, 0.15, 0.95)),
    ((0.10, 0.95, 0.80), (0.15, 0.60, 0.95), (0.80, 0.30, 0.95)),
)
_VERTEX = """
attribute vec2 a_pos; varying vec2 p;
void main() { p = a_pos * vec2(1.7778, 1.0); gl_Position = vec4(a_pos, 0.0, 1.0); }
"""
_HEAD = """
#ifdef GL_FRAGMENT_PRECISION_HIGH
precision highp float;
#else
precision mediump float;
#endif
varying vec2 p; uniform float t, light; uniform vec3 low, middle, high;
"""
# p goes from -1.78 to 1.78 and from -1 (the bottom) to 1.
SCENES = {
    # Curtains of northern light. Fine rays wander through them.
    "aurora": """
vec3 curtain(float shift, float base, vec3 foot, vec3 top) {
    float x = p.x + shift + 0.22 * sin(p.y * 1.7 + t * 0.21 + shift);
    float y = p.y - base - 0.26 * sin(x * 1.3 + t * 0.13) - 0.10 * sin(x * 3.1 - t * 0.19);
    float rays = 0.55 + 0.45 * sin(x * 17.0 + 3.0 * sin(x * 2.3 + t * 0.23) + t * 0.31);
    float veil = 0.5 + 0.5 * sin(x * 1.1 - t * 0.11 + shift * 2.0);
    float up = max(y, 0.0);
    float shine = exp2(-up * (2.6 + 1.6 * rays)) * smoothstep(-0.07, 0.03, y);
    return mix(foot, top, min(1.0, up * 1.3)) * shine * veil * veil * (0.35 + 0.65 * rays);
}
void main() {
    vec3 c = curtain(0.0, -0.45, low, high) * 0.75 + curtain(2.4, -0.15, middle, high) * 0.45;
    gl_FragColor = vec4(c * light, 1.0);
}""",
    # A ribbon of fine threads that turns in the dark.
    "silk": """
void main() {
    float x = p.x * 0.9;
    float middle_line = 0.42 * sin(x * 1.25 + t * 0.17) + 0.16 * sin(x * 2.7 - t * 0.23);
    float wide = 0.10 + 0.34 * abs(sin(x * 0.85 - t * 0.12 + 0.6));
    float d = (p.y - middle_line) / wide;
    float edge = max(0.0, 1.0 - d * d * d * d);
    float n = d * 9.0 + 1.2 * sin(x * 1.9 + t * 0.29);
    float thread = abs(fract(n) - 0.5) * 2.0;
    float thin = clamp(0.085 / wide, 0.16, 0.55);
    float line = 1.0 - smoothstep(0.0, thin, 1.0 - thread);
    float glow = 0.10 * edge * edge;
    float wave = 0.45 + 0.55 * sin(x * 1.6 - t * 0.47 + d * 1.1);
    vec3 c = mix(mix(low, middle, d * 0.5 + 0.5), high, 0.5 + 0.5 * sin(x * 0.9 + t * 0.09));
    gl_FragColor = vec4(c * (line * edge * (0.45 + 0.85 * wave * wave) + glow) * light, 1.0);
}""",
    # Soft drops of color that melt into each other and part again. Only their edges shine.
    "drops": """
void main() {
    float f = 0.0;
    f += 0.075 / (0.03 + dot(p - vec2(1.05 * sin(t * 0.11), 0.55 * cos(t * 0.17)), p - vec2(1.05 * sin(t * 0.11), 0.55 * cos(t * 0.17))));
    f += 0.060 / (0.03 + dot(p - vec2(1.25 * cos(t * 0.09 + 1.0), 0.60 * sin(t * 0.13 + 2.0)), p - vec2(1.25 * cos(t * 0.09 + 1.0), 0.60 * sin(t * 0.13 + 2.0))));
    f += 0.050 / (0.03 + dot(p - vec2(0.80 * sin(t * 0.15 + 4.0), 0.65 * sin(t * 0.10 + 0.5)), p - vec2(0.80 * sin(t * 0.15 + 4.0), 0.65 * sin(t * 0.10 + 0.5))));
    f += 0.040 / (0.03 + dot(p - vec2(1.35 * cos(t * 0.12 + 3.0), 0.50 * cos(t * 0.19)), p - vec2(1.35 * cos(t * 0.12 + 3.0), 0.50 * cos(t * 0.19))));
    float a = abs(f - 0.62), b = abs(f - 0.40), d = abs(f - 0.27);
    float rim = 0.020 / (0.020 + a * a * 9.0) + 0.45 * 0.006 / (0.006 + b * b * 9.0) + 0.22 * 0.002 / (0.002 + d * d * 9.0);
    float turn = 0.5 + 0.5 * sin(p.x * 1.5 + p.y * 2.1 + t * 0.21);
    vec3 c = mix(mix(low, middle, turn), high, 0.5 + 0.5 * sin(p.y * 1.9 - p.x * 1.1 - t * 0.16));
    gl_FragColor = vec4(c * max(0.0, rim - 0.035) * 0.8 * light, 1.0);
}""",
}


class Saver:
    """``draw`` fills the whole picture. The pen can write on it afterwards."""

    def __init__(self, pen, seed=None):
        self.pen, self.gl, self.programs = pen, pen.gl, {}
        chance = random.Random(seed)  # noqa: S311  # nosec B311: only so that not every evening is the same
        self.order, self.start = chance.sample(list(SCENES), len(SCENES)), chance.uniform(0, 400)
        self.colors = chance.randrange(len(PALETTES))

    def _program(self, name):
        if name not in self.programs:
            program = self.pen.program(_VERTEX, _HEAD + SCENES[name], (b"a_pos",))
            self.programs[name] = program, {what: self.gl.glGetUniformLocation(program, what.encode()) for what in ("t", "light", "low", "middle", "high")}
        return self.programs[name]

    def draw(self, seconds, light=1.0):
        gl, number, within = self.gl, int(seconds // EACH), seconds % EACH
        light *= min(1.0, within / FADE, (EACH - within) / FADE)
        if light <= 0:
            return
        program, places = self._program(self.order[number % len(self.order)])
        palette = PALETTES[(self.colors + number) % len(PALETTES)]
        gl.glUseProgram(program)
        gl.glUniform1f(places["t"], math.fmod(self.start + seconds, 4000))
        gl.glUniform1f(places["light"], light * light * (3 - 2 * light))
        for name, color in zip(("low", "middle", "high"), palette, strict=True):
            gl.glUniform3f(places[name], *color)
        gl.glBindBuffer(G.ARRAY_BUFFER, 0)
        corners = (C.c_float * 8)(-1, -1, 1, -1, -1, 1, 1, 1)
        for index in 1, 2:
            gl.glDisableVertexAttribArray(index)
        gl.glEnableVertexAttribArray(0)
        gl.glVertexAttribPointer(0, 2, G.FLOAT, 0, 8, C.cast(corners, C.c_void_p))
        gl.glDrawArrays(G.TRIANGLE_STRIP, 0, 4)
        self.pen.resume()
