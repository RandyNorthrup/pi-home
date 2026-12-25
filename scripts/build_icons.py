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


def wifi(pen):
    for radius in (84, 57, 30):
        pen.pieslice((64 - radius, 104 - radius, 64 + radius, 104 + radius), 225, 315, fill=255)
        pen.pieslice((64 - radius + 14, 104 - radius + 14, 64 + radius - 14, 104 + radius - 14), 220, 320, fill=0)
    pen.pieslice((48, 88, 80, 120), 225, 315, fill=255)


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
    icons = (phone, gear, power, wifi, pad, bag, back)
    sheet = Image.new("L", (SIZE * len(icons), SIZE))
    for number, icon in enumerate(icons):
        image = Image.new("L", (SIZE * FINE, SIZE * FINE))
        icon(Large(image))
        sheet.paste(image.resize((SIZE, SIZE), Image.Resampling.LANCZOS), (number * SIZE, 0))
    sheet.save(OUT, optimize=True)


if __name__ == "__main__":
    main()
