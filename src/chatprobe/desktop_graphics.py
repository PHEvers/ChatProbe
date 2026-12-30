"""Small antialiased PNG assets for Tk, with no image-library dependency."""

import struct
import zlib
from functools import lru_cache
from math import hypot, sqrt
from tkinter import PhotoImage


def rgba_png(width, height, rows):
    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))

    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(b"".join(rows))) + chunk(b"IEND", b""))


def rgb(color):
    return tuple(bytes.fromhex(color.lstrip("#")))


def opacity(distance):
    return round(255 * min(1, max(0, .5 - distance)))


@lru_cache(maxsize=96)
def rounded_png(width, height, radius, fill, outline=None, stroke=1):
    fill_color = rgb(fill)
    edge_color = rgb(outline) if outline else fill_color
    radius = min(radius, width // 2, height // 2)
    edge = min(max(radius, stroke) + 1, width // 2)

    def pixel(x, y):
        # Signed distance at the pixel center gives coverage for the outer edge and the stroke.
        dx = radius - min(x + .5, width - x - .5)
        dy = radius - min(y + .5, height - y - .5)
        distance = hypot(max(0, dx), max(0, dy)) + min(0, max(dx, dy)) - radius
        alpha = opacity(distance)
        inner = min(alpha, opacity(distance + stroke)) if outline else alpha
        color = (tuple((base * inner + rim * (alpha - inner)) // alpha
                       for base, rim in zip(fill_color, edge_color)) if alpha else fill_color)
        return bytes((*color, alpha))

    def row(y):
        left = [pixel(x, y) for x in range(edge)]
        center = pixel(edge, y) if width > 2 * edge else b""
        return b"\0" + b"".join(left) + center * (width - 2 * edge) + b"".join(reversed(left))

    rows = [row(y) for y in range(min(edge, height // 2))]
    middle = [row(height // 2)] * (height - 2 * len(rows))
    return rgba_png(width, height, rows + middle + rows[::-1])


def rounded_image(master, width, height, radius, fill, outline=None, stroke=1):
    return PhotoImage(master=master, data=rounded_png(width, height, radius, fill, outline, stroke), format="png")


NAV_PATHS = {
    "play": (((5, 3), (13, 8), (5, 13), (5, 3)),),
    "queue": tuple(path for y in (4, 8, 12) for path in (((2.5, y), (3.5, y)), ((7, y), (14, y)))),
    "library": (((2.5, 3.5), (7, 3.5), (7, 12.5), (2.5, 12.5), (2.5, 3.5)),
                ((9, 3.5), (13.5, 3.5), (13.5, 12.5), (9, 12.5), (9, 3.5))),
    "history": (((8, 4), (8, 8), (11, 9.5)),),
    "settings": (((2, 5), (14, 5)), ((2, 11), (14, 11)), ((5, 3), (5, 7)), ((11, 9), (11, 13))),
    "chevron": (((5, 6.5), (8, 9.5), (11, 6.5)),),
}


def icon_png(name, color, size):
    segments = [(x, y, a - x, b - y) for path in NAV_PATHS[name]
                for (x, y), (a, b) in zip(path, path[1:])]
    base = bytes(rgb(color))
    scale = size / 16

    def distance(x, y, segment):
        start_x, start_y, dx, dy = segment
        length_squared = dx * dx + dy * dy
        position = max(0, min(1, ((x - start_x) * dx + (y - start_y) * dy) / length_squared))
        return hypot(x - start_x - position * dx, y - start_y - position * dy)

    def pixel(px, py):
        x, y = (px + .5) / scale, (py + .5) / scale
        gap = min(distance(x, y, segment) for segment in segments)
        if name == "history":
            gap = min(gap, abs(sqrt((x - 8) ** 2 + (y - 8) ** 2) - 6))
        return base + bytes((opacity((gap - .65) * scale),))

    return rgba_png(size, size, [b"\0" + b"".join(pixel(x, y) for x in range(size)) for y in range(size)])


def icon_image(master, name, color, size):
    return PhotoImage(master=master, data=icon_png(name, color, size), format="png")
