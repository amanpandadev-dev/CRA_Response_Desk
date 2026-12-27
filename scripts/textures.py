"""Draws the cloth and the woven lines behind the pages. Run it again after changing a number: python3 scripts/textures.py"""
import math
import pathlib
import random
import struct
import zlib

OUT = pathlib.Path(__file__).parent.parent / "frontend/src/textures"
SIZE = 360  # shown at 180 px, so it stays sharp on dense screens


def smooth(cells_x: int, cells_y: int, rnd: random.Random):
    """Noise that repeats at the edges of the tile."""
    grid = [[rnd.uniform(-1, 1) for _ in range(cells_x)] for _ in range(cells_y)]

    def at(x: float, y: float) -> float:
        gx, gy = x / SIZE * cells_x, y / SIZE * cells_y
        ix, iy = int(gx), int(gy)
        fx, fy = (t * t * (3 - 2 * t) for t in (gx - ix, gy - iy))
        a, b = grid[iy % cells_y], grid[(iy + 1) % cells_y]
        top = a[ix % cells_x] * (1 - fx) + a[(ix + 1) % cells_x] * fx
        low = b[ix % cells_x] * (1 - fx) + b[(ix + 1) % cells_x] * fx
        return top * (1 - fy) + low * fy

    return at


def twill(name: str, light: float, dark: float) -> None:
    """Threads that fall to the right, uneven like cloth. light and dark: the strongest cover with white and with black."""
    rnd = random.Random(7)  # noqa: S311  the same cloth every time
    bend, worn, thread, grain = smooth(9, 9, rnd), smooth(6, 14, rnd), smooth(60, 120, rnd), smooth(180, 180, rnd)
    shades = [(0, round(255 * dark * (7 - i) / 7)) for i in range(7)] + [(255, round(255 * light * i / 8)) for i in range(9)]
    rows = bytearray()
    for y in range(SIZE):
        line = []
        for x in range(SIZE):
            wave = math.sin(2 * math.pi * (46 * y - 21 * x) / SIZE + 0.9 * bend(x, y) + 0.8 * thread(x, y))
            v = 0.62 * wave * (0.8 + 0.35 * worn(x, y)) + 0.28 * thread(x, y) + 0.3 * grain(x, y)
            line.append(max(0, min(15, round(7 + 8 * v))))
        rows += b"\0" + bytes(a << 4 | b for a, b in zip(line[::2], line[1::2], strict=True))

    def chunk(kind: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))

    (OUT / name).write_bytes(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", SIZE, SIZE, 4, 3, 0, 0, 0))
                             + chunk(b"PLTE", b"".join(bytes([c] * 3) for c, _ in shades)) + chunk(b"tRNS", bytes(a for _, a in shades))
                             + chunk(b"IDAT", zlib.compress(bytes(rows), 9)) + chunk(b"IEND", b""))


def lines(name: str, colour: str) -> None:
    """Two families of waves that cross, as on a banknote."""
    n, step = 240, 12
    down = ["M" + " ".join(f"{x + 26 * math.sin(2 * math.pi * y / n):.1f} {y}" for y in range(-step, n + 2 * step, step)) for x in range(-36, n + 48, 12)]
    across = ["M" + " ".join(f"{x} {y + 26 * math.sin(2 * math.pi * x / n + 1.6):.1f}" for x in range(-step, n + 2 * step, step)) for y in range(-36, n + 48, 12)]
    (OUT / name).write_text(f'<svg xmlns="http://www.w3.org/2000/svg" width="{n}" height="{n}" fill="none" stroke="{colour}" stroke-width="1"><path d="{"".join(down + across)}"/></svg>\n')


if __name__ == "__main__":
    twill("paper.png", 0.55, 0.055)
    twill("ink.png", 0.06, 0.5)
    twill("denim.png", 0.17, 0.30)
    lines("lines-paper.svg", "#141416")
    lines("lines-ink.svg", "#ffffff")
