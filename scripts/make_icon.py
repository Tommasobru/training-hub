"""Genera l'icona dell'app (PNG 1024×1024) usando solo la libreria standard.

Tre anelli concentrici (nuoto, bici, corsa) + punto centrale (palestra) su fondo scuro arrotondato.
Uso: python scripts/make_icon.py <output.png>
"""
import math
import struct
import sys
import zlib

SIZE = 1024
BG_TOP, BG_BOTTOM = (28, 31, 38), (14, 15, 19)
RINGS = [  # (raggio, spessore, colore)
    (360, 64, (37, 125, 224)),   # nuoto
    (270, 64, (244, 114, 48)),   # bici
    (180, 64, (0, 184, 148)),    # corsa
]
DOT = (78, (242, 166, 0))        # palestra
CORNER = 225


def coverage(d: float) -> float:
    """Anti-aliasing: d = distanza firmata dal bordo (negativa dentro)."""
    return max(0.0, min(1.0, 0.5 - d))


def blend(dst, src, a):
    return tuple(round(dst[i] * (1 - a) + src[i] * a) for i in range(3))


def rounded_rect_sd(x: float, y: float) -> float:
    half = SIZE / 2 - 8
    qx, qy = abs(x) - (half - CORNER), abs(y) - (half - CORNER)
    outside = math.hypot(max(qx, 0), max(qy, 0))
    return outside + min(max(qx, qy), 0) - CORNER


def pixel(px: int, py: int):
    x, y = px + 0.5 - SIZE / 2, py + 0.5 - SIZE / 2
    a_bg = coverage(rounded_rect_sd(x, y))
    if a_bg <= 0:
        return (0, 0, 0, 0)
    t = py / SIZE
    col = tuple(round(BG_TOP[i] * (1 - t) + BG_BOTTOM[i] * t) for i in range(3))
    r = math.hypot(x, y)
    for radius, width, color in RINGS:
        col = blend(col, color, coverage(abs(r - radius) - width / 2))
    col = blend(col, DOT[1], coverage(r - DOT[0]))
    return (*col, round(255 * a_bg))


def write_png(path: str) -> None:
    raw = bytearray()
    for py in range(SIZE):
        raw.append(0)
        for px in range(SIZE):
            raw.extend(pixel(px, py))

    def chunk(tag: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)

    png = b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", SIZE, SIZE, 8, 6, 0, 0, 0))
    png += chunk(b"IDAT", zlib.compress(bytes(raw), 9)) + chunk(b"IEND", b"")
    with open(path, "wb") as f:
        f.write(png)


if __name__ == "__main__":
    write_png(sys.argv[1] if len(sys.argv) > 1 else "icon.png")
