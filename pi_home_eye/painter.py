"""Draws what the display shows once more, into a buffer of the video encoder.

The graphics chip does this. It also brings pictures of different sizes and kinds of
color to one, and puts them on top of each other like the display does.
"""

import ctypes as C
import os

from .display import LINEAR, INVALID, Picture
from .kernel import Trouble

_XRGB = 0x34325258          # DRM_FORMAT_XRGB8888
_KEYS = (                   # EGL_DMA_BUF_PLANE...: fd, offset, pitch, modifier low and high of each part of a picture
    (0x3272, 0x3273, 0x3274, 0x3443, 0x3444), (0x3275, 0x3276, 0x3277, 0x3445, 0x3446), (0x3278, 0x3279, 0x327A, 0x3447, 0x3448),
)
_VERTEX = b"""attribute vec2 corner; uniform vec4 place, part; varying vec2 at;
void main() { at = part.xy + corner * part.zw; gl_Position = vec4(place.xy + corner * place.zw, 0.0, 1.0); }"""
_FRAGMENT = b"""#extension GL_OES_EGL_image_external : require
precision mediump float; uniform samplerExternalOES image; uniform float alpha; varying vec2 at;
void main() { vec4 color = texture2D(image, at); gl_FragColor = vec4(color.bgr, OPAQUE) * alpha; }"""      # the encoder takes red for blue in this kind of buffer
_OUTSIDE, _TEXTURE = 0x8D65, 0x0DE1


def _bind(library, name, result, *arguments):
    function = getattr(library, name)
    function.restype, function.argtypes = result, arguments
    return function


class Painter:
    """Draws what the display shows into buffers for the encoder."""

    def __init__(self, width, height, count, node="/dev/dri/renderD128"):
        self.width, self.height = width, height
        self._fd = os.open(node, os.O_RDWR | os.O_CLOEXEC)
        self._load()
        self._context()
        self.programs = {solid: self._program(solid) for solid in (True, False)}
        corners = (C.c_float * 8)(0, 0, 1, 0, 0, 1, 1, 1)
        self._corners = corners
        self.gl("glVertexAttribPointer", None, C.c_uint, C.c_int, C.c_uint, C.c_ubyte, C.c_int, C.c_void_p)(0, 2, 0x1406, 0, 0, C.addressof(corners))
        self.gl("glEnableVertexAttribArray", None, C.c_uint)(0)
        self.targets = [self._target() for _ in range(count)]

    def _load(self):
        self.gbm, self.egl, self.gles = C.CDLL("libgbm.so.1"), C.CDLL("libEGL.so.1"), C.CDLL("libGLESv2.so.2")
        address = _bind(self.egl, "eglGetProcAddress", C.c_void_p, C.c_char_p)
        self._make = C.CFUNCTYPE(C.c_void_p, C.c_void_p, C.c_void_p, C.c_uint, C.c_void_p, C.POINTER(C.c_int))(address(b"eglCreateImageKHR"))
        self._break = C.CFUNCTYPE(C.c_uint, C.c_void_p, C.c_void_p)(address(b"eglDestroyImageKHR"))
        self._open = C.CFUNCTYPE(C.c_void_p, C.c_uint, C.c_void_p, C.c_void_p)(address(b"eglGetPlatformDisplayEXT"))
        self._use = C.CFUNCTYPE(None, C.c_uint, C.c_void_p)(address(b"glEGLImageTargetTexture2DOES"))
        texture, number = C.c_uint, C.c_int
        self.bind, self.delete = self.gl("glBindTexture", None, texture, texture), self.gl("glDeleteTextures", None, number, C.POINTER(texture))
        self.names, self.set = self.gl("glGenTextures", None, number, C.POINTER(texture)), self.gl("glTexParameteri", None, texture, texture, number)
        self.uniform4 = self.gl("glUniform4f", None, number, *(C.c_float,) * 4)
        self.uniform1, self.draw = self.gl("glUniform1f", None, number, C.c_float), self.gl("glDrawArrays", None, texture, number, number)
        self.target, self.clear = self.gl("glBindFramebuffer", None, texture, texture), self.gl("glClear", None, texture)
        self.enable, self.disable, self.use = (self.gl(name, None, texture) for name in ("glEnable", "glDisable", "glUseProgram"))
        self.finish = self.gl("glFinish", None)

    def gl(self, name, result, *arguments):
        return _bind(self.gles, name, result, *arguments)

    def _context(self):
        self._device = _bind(self.gbm, "gbm_create_device", C.c_void_p, C.c_int)(self._fd)
        self.display = self._open(0x31D7, self._device, None)       # EGL_PLATFORM_GBM_KHR
        if not self.display or not _bind(self.egl, "eglInitialize", C.c_uint, C.c_void_p, C.c_void_p, C.c_void_p)(self.display, None, None):
            raise Trouble("the graphics chip cannot be used")
        _bind(self.egl, "eglBindAPI", C.c_uint, C.c_uint)(0x30A0)    # OpenGL ES
        wanted = (C.c_int * 3)(0x3098, 2, 0x3038)
        self._context_ = _bind(self.egl, "eglCreateContext", C.c_void_p, C.c_void_p, C.c_void_p, C.c_void_p, C.c_void_p)(self.display, None, None, wanted)
        if not self._context_ or not _bind(self.egl, "eglMakeCurrent", C.c_uint, *(C.c_void_p,) * 4)(self.display, None, None, self._context_):
            raise Trouble("the graphics chip gives no OpenGL ES 2")

    def _program(self, solid):
        """One that ignores how transparent a picture is, for the one behind all others, and one that does not."""
        create, source = self.gl("glCreateShader", C.c_uint, C.c_uint), self.gl("glShaderSource", None, C.c_uint, C.c_int, C.POINTER(C.c_char_p), C.c_void_p)
        program = self.gl("glCreateProgram", C.c_uint)()
        for kind, text in ((0x8B31, _VERTEX), (0x8B30, _FRAGMENT.replace(b"OPAQUE", b"1.0" if solid else b"color.a"))):
            shader = create(kind)
            source(shader, 1, C.byref(C.c_char_p(text)), None)
            self.gl("glCompileShader", None, C.c_uint)(shader)
            self.gl("glAttachShader", None, C.c_uint, C.c_uint)(program, shader)
        self.gl("glBindAttribLocation", None, C.c_uint, C.c_uint, C.c_char_p)(program, 0, b"corner")
        self.gl("glLinkProgram", None, C.c_uint)(program)
        good = C.c_int()
        self.gl("glGetProgramiv", None, C.c_uint, C.c_uint, C.POINTER(C.c_int))(program, 0x8B82, C.byref(good))
        if not good.value:
            raise Trouble("the graphics chip does not take the program")
        where = self.gl("glGetUniformLocation", C.c_int, C.c_uint, C.c_char_p)
        return program, where(program, b"place"), where(program, b"part"), where(program, b"alpha")

    def _image(self, picture):
        """What the chip needs to know to use a buffer of somebody else."""
        facts = [0x3057, picture.width, 0x3056, picture.height, 0x3271, _signed32(picture.form)]
        for at, (fd, offset, pitch, low, high) in enumerate(_KEYS[:len(picture.fds)]):
            facts += [fd, picture.fds[at], offset, picture.offsets[at], pitch, picture.pitches[at]]
            if picture.modifier != INVALID:
                facts += [low, _signed32(picture.modifier & 0xFFFFFFFF), high, _signed32(picture.modifier >> 32)]
        image = self._make(self.display, None, 0x3270, None, (C.c_int * (len(facts) + 1))(*facts, 0x3038))
        if not image:
            raise Trouble(f"the graphics chip cannot read a picture of the kind {picture.form:#x} with {picture.modifier:#x}")
        return image

    def _texture(self, image, kind):
        name = C.c_uint()
        self.names(1, C.byref(name))
        self.bind(kind, name)
        for what, value in ((0x2800, 0x2601), (0x2801, 0x2601), (0x2802, 0x812F), (0x2803, 0x812F)):
            self.set(kind, what, value)
        self._use(kind, image)
        return name

    def _target(self):
        """A buffer that the chip can draw to and the encoder can read: (fd, bytes in a line, framebuffer)."""
        make = _bind(self.gbm, "gbm_bo_create", C.c_void_p, C.c_void_p, *(C.c_uint32,) * 4)
        buffer = make(self._device, self.width, self.height, _XRGB, 1 << 4 | 1 << 2)      # LINEAR, RENDERING
        if not buffer:
            raise Trouble("there is no memory for the video")
        fd, pitch = _bind(self.gbm, "gbm_bo_get_fd", C.c_int, C.c_void_p)(buffer), _bind(self.gbm, "gbm_bo_get_stride", C.c_uint32, C.c_void_p)(buffer)
        texture = self._texture(self._image(Picture(self.width, self.height, _XRGB, (fd,), (pitch,), (0,), LINEAR)), _TEXTURE)
        name = C.c_uint()
        self.gl("glGenFramebuffers", None, C.c_int, C.POINTER(C.c_uint))(1, C.byref(name))
        self.target(0x8D40, name)
        self.gl("glFramebufferTexture2D", None, *(C.c_uint,) * 4, C.c_int)(0x8D40, 0x8CE0, _TEXTURE, texture, 0)
        if self.gl("glCheckFramebufferStatus", C.c_uint, C.c_uint)(0x8D40) != 0x8CD5:
            raise Trouble("the graphics chip cannot draw for the encoder")
        return fd, pitch, name

    def paint(self, number, pictures, size):
        """Draw ``pictures``, a list of (Layer, Picture), into a target. ``size`` is that of the display."""
        self.target(0x8D40, self.targets[number][2])
        self.gl("glViewport", None, *(C.c_int,) * 4)(0, 0, self.width, self.height)
        self.disable(0x0BE2)
        behind = bool(pictures) and pictures[0][0].place == (0, 0, *size)
        if not behind:
            self.clear(0x4000)
        for at, (layer, picture) in enumerate(pictures):
            solid = at == 0
            program, place, part, alpha = self.programs[solid]
            self.use(program)
            if at == 1:
                self.enable(0x0BE2)
                self.gl("glBlendFunc", None, C.c_uint, C.c_uint)(1, 0x0303)
            image = self._image(picture)
            texture = self._texture(image, _OUTSIDE)
            x, y, wide, high = layer.place
            # The first line of a buffer is the top of the picture, for the display and for the encoder.
            self.uniform4(place, 2 * x / size[0] - 1, 2 * y / size[1] - 1, 2 * wide / size[0], 2 * high / size[1])
            self.uniform4(part, layer.part[0] / picture.width, layer.part[1] / picture.height, layer.part[2] / picture.width, layer.part[3] / picture.height)
            self.uniform1(alpha, layer.alpha)
            self.draw(5, 0, 4)
            self.delete(1, C.byref(texture))
            self._break(self.display, image)
        self.finish()


def _signed32(value):
    return value - (1 << 32) if value >> 31 else value
