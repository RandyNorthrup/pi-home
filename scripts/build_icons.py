#!/usr/bin/env python3
"""Draw the icons of the home screen into ``pi_home/assets/icons.png``, white on clear, side by side. Run on a workstation."""

import math
from pathlib import Path

from PIL import Image, ImageDraw

SIZE, FINE = 128, 8
OUT = Path(__file__).resolve().parent.parent / "pi_home" / "assets" / "icons.png"


def phone(pen):
    pen.rounded_rectangle((38, 14, 90, 114), 12, fill=255)
    pen.rounded_rectangle((45, 26, 83, 94), 3, fill=0)
    pen.ellipse((59, 99, 69, 109), fill=0)


def gear(pen):
    for i in range(8):
        angle = i * math.pi / 4
        x, y, sx, sy = 64 + 41 * math.cos(angle), 64 + 41 * math.sin(angle), -math.sin(angle), math.cos(angle)
        dx, dy = math.cos(angle), math.sin(angle)
        pen.polygon([(x + a * sx * w + b * dx, y + a * sy * w + b * dy) for a, b, w in ((-1, -12, 13), (1, -12, 13), (1, 11, 9), (-1, 11, 9))], fill=255)
    pen.ellipse((26, 26, 102, 102), fill=255)
    pen.ellipse((47, 47, 81, 81), fill=0)


def power(pen):
    pen.arc((24, 28, 104, 108), -55, 235, fill=255, width=12)
    pen.rounded_rectangle((58, 14, 70, 64), 6, fill=255)


def dot(pen):
    """The parts of the icon for the Wi-Fi are drawn one by one, as many as its signal is strong."""
    pen.ellipse((53, 87, 75, 109), fill=255)


def arc(radius):
    def draw(pen):
        pen.pieslice((64 - radius, 102 - radius, 64 + radius, 102 + radius), 225, 315, fill=255)
        pen.pieslice((64 - radius + 13, 102 - radius + 13, 64 + radius - 13, 102 + radius - 13), 220, 320, fill=0)
    return draw


def cut(pen):
    """The room around the line through an icon."""
    pen.line([(18, 22), (106, 110)], width=26, fill=255)


def slash(pen):
    pen.line([(20, 24), (104, 108)], width=9, fill=255)


def bluetooth(pen):
    pen.line([(36, 40), (90, 88), (63, 112), (63, 16), (90, 40), (36, 88)], width=10, fill=255, joint="curve")
    for x, y in ((36, 40), (36, 88)):
        pen.ellipse((x - 5, y - 5, x + 5, y + 5), fill=255)


def link(pen):
    """Two rings that hold each other, for the hotspot and its phones."""
    pen.rounded_rectangle((6, 42, 76, 86), 22, outline=255, width=11)
    pen.rounded_rectangle((52, 42, 122, 86), 22, outline=0, width=21)
    pen.rounded_rectangle((52, 42, 122, 86), 22, outline=255, width=11)
    pen.rectangle((58, 75, 72, 90), fill=0)
    pen.rounded_rectangle((44, 75, 70, 86), 4, fill=255)


def cable(pen):
    pen.rounded_rectangle((44, 14, 84, 48), 6, fill=255)
    pen.rounded_rectangle((12, 80, 52, 114), 6, fill=255)
    pen.rounded_rectangle((76, 80, 116, 114), 6, fill=255)
    pen.rectangle((60, 46, 68, 68), fill=255)
    pen.rectangle((28, 60, 100, 68), fill=255)
    pen.rectangle((28, 62, 36, 82), fill=255)
    pen.rectangle((92, 62, 100, 82), fill=255)


def keyboard(pen):
    pen.rounded_rectangle((8, 32, 120, 96), 12, fill=255)
    for y, xs in ((44, range(20, 106, 15)), (58, range(20, 106, 15))):
        for x in xs:
            pen.rectangle((x, y, x + 8, y + 7), fill=0)
    pen.rectangle((36, 74, 92, 82), fill=0)


def mouse(pen):
    pen.rounded_rectangle((36, 12, 92, 116), 28, fill=255)
    pen.rounded_rectangle((60, 28, 68, 52), 4, fill=0)


def sound(pen):
    speaker(pen)
    wave(24)(pen)
    wave(44)(pen)


def speaker(pen):
    """The same in parts, for the volume."""
    pen.polygon([(16, 48), (38, 48), (66, 22), (66, 106), (38, 80), (16, 80)], fill=255)


def wave(radius):
    def draw(pen):
        pen.arc((66 - radius, 64 - radius, 66 + radius, 64 + radius), -48, 48, width=10, fill=255)
    return draw


def computer(pen):
    pen.rounded_rectangle((12, 20, 116, 90), 8, fill=255)
    pen.rectangle((22, 30, 106, 80), fill=0)
    pen.rectangle((54, 88, 74, 102), fill=255)
    pen.rounded_rectangle((38, 100, 90, 110), 4, fill=255)


def pad(pen):
    pen.rounded_rectangle((20, 38, 108, 84), 23, fill=255)
    pen.polygon([(22, 56), (10, 96), (24, 102), (46, 78)], fill=255)
    pen.polygon([(106, 56), (118, 96), (104, 102), (82, 78)], fill=255)
    pen.ellipse((8, 86, 26, 104), fill=255)
    pen.ellipse((102, 86, 120, 104), fill=255)
    pen.rectangle((35, 57, 53, 63), fill=0)
    pen.rectangle((41, 51, 47, 69), fill=0)
    for x, y in ((84, 52), (84, 68), (76, 60), (92, 60)):
        pen.ellipse((x - 4, y - 4, x + 4, y + 4), fill=0)


def bag(pen):
    pen.arc((42, 8, 86, 62), 180, 360, fill=255, width=9)
    pen.rounded_rectangle((20, 38, 108, 116), 15, fill=255)
    pen.arc((44, 34, 84, 80), 0, 180, fill=0, width=8)
    pen.ellipse((40, 51, 52, 63), fill=0)
    pen.ellipse((76, 51, 88, 63), fill=0)


def back(pen):
    pen.polygon([(78, 18), (90, 30), (56, 64), (90, 98), (78, 110), (32, 64)], fill=255)


def eye(pen):
    """Somebody looks at the display from elsewhere."""
    lid = [(x, math.sqrt(66.5 ** 2 - (x - 64) ** 2) - 32.5) for x in range(6, 123)]
    pen.polygon([(x, 64 - high) for x, high in lid] + [(x, 64 + high) for x, high in reversed(lid)], fill=255)
    pen.ellipse((41, 41, 87, 87), fill=0)
    pen.ellipse((51, 51, 77, 77), fill=255)


def card(pen):
    """The SD card, for the storage."""
    pen.rounded_rectangle((26, 12, 102, 116), 10, fill=255)
    pen.polygon([(80, 8), (106, 8), (106, 34)], fill=0)
    for x in (38, 54, 70):
        pen.rounded_rectangle((x, 24, x + 9, 48), 3, fill=0)


def check(pen):
    pen.line([(24, 66), (52, 94), (104, 36)], width=17, fill=255, joint="curve")
    for x, y in ((24, 66), (104, 36)):
        pen.ellipse((x - 8, y - 8, x + 8, y + 8), fill=255)


def folder(pen):
    pen.rounded_rectangle((12, 24, 62, 60), 9, fill=255)
    pen.rounded_rectangle((12, 36, 116, 106), 9, fill=255)


def up(pen):
    pen.polygon([(18, 78), (30, 90), (64, 56), (98, 90), (110, 78), (64, 32)], fill=255)


def down(pen):
    pen.polygon([(18, 50), (30, 38), (64, 72), (98, 38), (110, 50), (64, 96)], fill=255)


def bolt(pen):
    pen.polygon([(74, 8), (24, 72), (58, 72), (48, 120), (104, 50), (68, 50)], fill=255)


class Large:
    """Draws at a larger scale. All shapes are given for a square of 128."""

    def __init__(self, image):
        self.pen = ImageDraw.Draw(image)

    def __getattr__(self, name):
        def draw(box, *numbers, width=None, **options):
            box = [tuple(v * FINE for v in point) for point in box] if isinstance(box, list) else tuple(v * FINE for v in box)
            if name == "rounded_rectangle":
                numbers = [numbers[0] * FINE]
            if width:
                options["width"] = width * FINE
            getattr(self.pen, name)(box, *numbers, **options)
        return draw


def main():
    icons = (phone, gear, power, pad, bag, back, dot, arc(34), arc(60), arc(86), cut, slash, bluetooth, link, cable, keyboard, mouse, sound, computer, eye, speaker, wave(24), wave(44), card, check, folder, up, down, bolt)
    sheet = Image.new("L", (SIZE * len(icons), SIZE))
    for number, icon in enumerate(icons):
        image = Image.new("L", (SIZE * FINE, SIZE * FINE))
        icon(Large(image))
        sheet.paste(image.resize((SIZE, SIZE), Image.Resampling.LANCZOS), (number * SIZE, 0))
    sheet.save(OUT, optimize=True)


if __name__ == "__main__":
    main()
