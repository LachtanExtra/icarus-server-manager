"""Draws assets/icon.ico: a planet behind a ridge, over hazard tape."""

import math
import struct
import zlib
from pathlib import Path

AMBER, DARK, RUST = (242, 165, 30), (13, 16, 18), (120, 72, 18)


def pixel(x: float, y: float) -> tuple[int, int, int, int]:
    cut = 0.16
    if x + y < cut or (1 - x) + (1 - y) < cut:
        return 0, 0, 0, 0
    if y > 0.86:
        return (*(AMBER if (x + y) * 7 % 1 < 0.5 else DARK), 255)
    ridge = 0.62 + 0.13 * abs(((x * 2.6 + 0.35) % 1) * 2 - 1) - 0.10 * math.exp(-((x - 0.36) / 0.16) ** 2)
    if y > ridge:
        return (*DARK, 255)
    r = math.hypot(x - 0.55, y - 0.5)
    if r < 0.33:
        return (*(RUST if int((y - 0.17) * 22) % 3 == 0 and x < 0.62 else AMBER), 255)
    return (32, 38, 42, 255) if r > 0.38 else (62, 48, 28, 255)


def png(size: int) -> bytes:
    n, rows = 4, bytearray()
    for py in range(size):
        rows.append(0)
        for px in range(size):
            s = [pixel((px + (i + 0.5) / n) / size, (py + (j + 0.5) / n) / size) for i in range(n) for j in range(n)]
            a = sum(p[3] for p in s)
            rows += bytes([*(sum(p[c] * p[3] for p in s) // a if a else 0 for c in range(3)), a // len(s)])
    chunk = lambda k, d: struct.pack(">I", len(d)) + k + d + struct.pack(">I", zlib.crc32(k + d))
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", size, size, 8, 6, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(bytes(rows), 9)) + chunk(b"IEND", b""))


def main() -> None:
    sizes = (16, 24, 32, 48, 64, 128, 256)
    images = [png(s) for s in sizes]
    head, at = struct.pack("<HHH", 0, 1, len(sizes)), 6 + 16 * len(sizes)
    for s, data in zip(sizes, images):
        head += struct.pack("<BBBBHHII", s % 256, s % 256, 0, 0, 1, 32, len(data), at)
        at += len(data)
    out = Path(__file__).resolve().parent.parent / "assets" / "icon.ico"
    out.parent.mkdir(exist_ok=True)
    out.write_bytes(head + b"".join(images))
    print(f"Wrote {out}")


if __name__ == "__main__":
    main()
