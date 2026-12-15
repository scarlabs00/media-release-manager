"""Gera resources/icons/app.ico usando apenas a biblioteca padrão.

Uso: python tools/gerar_icone.py

O ícone é um quadrado escuro com cantos arredondados e um triângulo "play"
azul, nas resoluções 16, 32, 48, 64, 128 e 256 px (PNG embutido no ICO).
"""
from __future__ import annotations

import struct
import zlib
from pathlib import Path

BG = (24, 24, 28, 255)
BG_EDGE = (58, 58, 66, 255)
ACCENT = (61, 142, 245, 255)
SIZES = (16, 32, 48, 64, 128, 256)


def _png(width: int, height: int, pixels: bytes) -> bytes:
    """Monta um PNG RGBA a partir dos bytes de pixels (linhas com filtro 0)."""
    rows = b"".join(
        b"\x00" + pixels[y * width * 4:(y + 1) * width * 4] for y in range(height)
    )

    def chunk(tag: bytes, data: bytes) -> bytes:
        return (struct.pack(">I", len(data)) + tag + data
                + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF))

    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0))
        + chunk(b"IDAT", zlib.compress(rows, 9))
        + chunk(b"IEND", b"")
    )


def _inside_rounded(x: float, y: float, size: float, radius: float) -> bool:
    if x < radius and y < radius:
        return (x - radius) ** 2 + (y - radius) ** 2 <= radius ** 2
    if x > size - radius and y < radius:
        return (x - (size - radius)) ** 2 + (y - radius) ** 2 <= radius ** 2
    if x < radius and y > size - radius:
        return (x - radius) ** 2 + (y - (size - radius)) ** 2 <= radius ** 2
    if x > size - radius and y > size - radius:
        return (x - (size - radius)) ** 2 + (y - (size - radius)) ** 2 <= radius ** 2
    return True


def _inside_triangle(x: float, y: float, size: float) -> bool:
    """Triângulo de play: vértices (30%,25%), (30%,75%) e (76%,50%)."""
    ax, ay = 0.30 * size, 0.25 * size
    bx, by = 0.30 * size, 0.75 * size
    cx, cy = 0.76 * size, 0.50 * size
    d1 = (x - bx) * (ay - by) - (ax - bx) * (y - by)
    d2 = (x - cx) * (by - cy) - (bx - cx) * (y - cy)
    d3 = (x - ax) * (cy - ay) - (cx - ax) * (y - ay)
    has_neg = (d1 < 0) or (d2 < 0) or (d3 < 0)
    has_pos = (d1 > 0) or (d2 > 0) or (d3 > 0)
    return not (has_neg and has_pos)


def render(size: int) -> bytes:
    pixels = bytearray()
    radius = size * 0.22
    border = max(1.0, size * 0.045)
    for py in range(size):
        for px in range(size):
            x, y = px + 0.5, py + 0.5
            if not _inside_rounded(x, y, size, radius):
                pixels += bytes((0, 0, 0, 0))
                continue
            if _inside_triangle(x, y, size):
                pixels += bytes(ACCENT)
            elif not _inside_rounded(x, y, size - border * 2, max(1.0, radius - border)):
                pixels += bytes(BG_EDGE)
            else:
                pixels += bytes(BG)
    return _png(size, size, bytes(pixels))


def build_ico(target: Path) -> Path:
    images = [(size, render(size)) for size in SIZES]
    header = struct.pack("<HHH", 0, 1, len(images))
    offset = 6 + 16 * len(images)
    entries = bytearray()
    payload = bytearray()
    for size, data in images:
        dim = 0 if size >= 256 else size
        entries += struct.pack("<BBBBHHII", dim, dim, 0, 0, 1, 32, len(data), offset)
        payload += data
        offset += len(data)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(header + bytes(entries) + bytes(payload))
    return target


def main() -> int:
    root = Path(__file__).resolve().parent.parent
    target = build_ico(root / "resources" / "icons" / "app.ico")
    print(f"Ícone gerado: {target} ({target.stat().st_size} bytes)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
