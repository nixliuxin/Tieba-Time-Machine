"""
Draw the app icon: a rounded blue square with a white clock face and hands.

A plain, neutral mark (it is not, and must not resemble, Baidu Tieba's logo).

Usage:
    python packaging/make_icon.py <out.ico> [<preview.png>]
"""

import sys

from PIL import Image, ImageDraw

BLUE = (64, 150, 255, 255)
BLUE_DARK = (43, 118, 224, 255)
WHITE = (255, 255, 255, 255)
SIZES = [16, 24, 32, 48, 64, 128, 256]


def draw(size: int = 1024) -> Image.Image:
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    pad = size * 0.06
    radius = size * 0.22
    # body with a subtle vertical gradient
    body = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    bd = ImageDraw.Draw(body)
    for y in range(size):
        t = y / (size - 1)
        color = tuple(int(BLUE[i] * (1 - t) + BLUE_DARK[i] * t) for i in range(4))
        bd.line([(0, y), (size, y)], fill=color)
    mask = Image.new("L", (size, size), 0)
    ImageDraw.Draw(mask).rounded_rectangle([pad, pad, size - pad, size - pad], radius=radius, fill=255)
    img.paste(body, (0, 0), mask)

    # clock face
    c = size / 2
    r = size * 0.27
    ring = size * 0.055
    d.ellipse([c - r, c - r, c + r, c + r], outline=WHITE, width=int(ring))
    # hands: hour to ten o'clock, minute to twelve
    hand = int(size * 0.05)
    d.line([(c, c), (c, c - r * 0.62)], fill=WHITE, width=hand)
    d.line([(c, c), (c - r * 0.45, c - r * 0.2)], fill=WHITE, width=hand)
    dot = size * 0.04
    d.ellipse([c - dot, c - dot, c + dot, c + dot], fill=WHITE)
    # a small arrow on the ring: "back in time"
    a = size * 0.09
    ax, ay = c - r * 0.98, c + r * 0.02
    d.polygon([(ax - a * 0.6, ay - a * 0.1), (ax + a * 0.6, ay - a * 0.1), (ax, ay + a * 0.7)], fill=WHITE)
    return img


def main():
    if len(sys.argv) < 2:
        print(__doc__)
        sys.exit(2)
    img = draw()
    img.save(sys.argv[1], format="ICO", sizes=[(s, s) for s in SIZES])
    if len(sys.argv) > 2:
        img.resize((256, 256), Image.LANCZOS).save(sys.argv[2])
    print(f"Icon written: {sys.argv[1]}")


if __name__ == "__main__":
    main()
