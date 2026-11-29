#!/usr/bin/env python3
"""Tile screenshots into one PNG montage, long side at most 7800 px. No ImageMagick needed.

Usage: montage.py <out.png> <image> [image ...] [--columns N] [--width W]

Tiles are scaled to width W (default 400 px; smaller when the montage would pass 7800 px), in order,
left to right and top to bottom, on white with a 12 px gap. Scaling uses macOS `sips`, or Pillow
when sips is missing. Tiles carry no labels: the tile order is printed and written to <out>.txt.
"""

from __future__ import annotations

import argparse
import os
import shutil
import struct
import subprocess
import sys
import tempfile
import zlib

LONG_SIDE = 7800
GAP = 12


def size_of(path: str) -> tuple:
    with open(path, "rb") as handle:
        head = handle.read(24)
    if head[:8] == b"\x89PNG\r\n\x1a\n":
        return struct.unpack(">II", head[16:24])
    if shutil.which("sips"):
        out = subprocess.run(["sips", "-g", "pixelWidth", "-g", "pixelHeight", path], capture_output=True, text=True).stdout
        values = [int(line.split(":")[1]) for line in out.splitlines() if line.strip().startswith("pixel")]
        if len(values) == 2:
            return tuple(values)
    from PIL import Image  # noqa: PLC0415

    with Image.open(path) as image:
        return image.size


def read_bmp(path: str) -> tuple:
    """Top-down RGB rows of a 24- or 32-bit uncompressed BMP (what sips writes)."""
    data = open(path, "rb").read()
    offset = struct.unpack_from("<I", data, 10)[0]
    width, height = struct.unpack_from("<ii", data, 18)
    bits, compression = struct.unpack_from("<HI", data, 28)
    if bits not in (24, 32) or compression not in (0, 3):
        raise ValueError(f"unsupported BMP from sips: {bits} bit, compression {compression}")
    if compression == 3 and struct.unpack_from("<III", data, 54) != (0x00FF0000, 0x0000FF00, 0x000000FF):
        raise ValueError("unsupported BMP channel masks")
    step = bits // 8
    stride = (width * step + 3) & ~3
    rows = []
    for y in range(abs(height)):
        start = offset + y * stride
        raw = data[start:start + width * step]
        rgb = bytearray(width * 3)
        rgb[0::3], rgb[1::3], rgb[2::3] = raw[2::step], raw[1::step], raw[0::step]
        rows.append(bytes(rgb))
    if height > 0:
        rows.reverse()
    return width, rows


def scaled(path: str, width: int, work: str) -> tuple:
    if shutil.which("sips"):
        out = os.path.join(work, f"{len(os.listdir(work))}.bmp")
        subprocess.run(["sips", "-s", "format", "bmp", "--resampleWidth", str(width), path, "--out", out],
                       check=True, capture_output=True)
        return read_bmp(out)
    try:
        from PIL import Image  # noqa: PLC0415
    except ImportError:
        sys.exit("montage.py needs macOS sips or Pillow")
    with Image.open(path) as image:
        rgb = image.convert("RGB")
        rgb = rgb.resize((width, max(1, round(rgb.height * width / rgb.width))))
        raw = rgb.tobytes()
    return width, [raw[y * width * 3:(y + 1) * width * 3] for y in range(len(raw) // (width * 3))]


def write_png(path: str, width: int, rows: list) -> None:
    def chunk(kind: bytes, body: bytes) -> bytes:
        return struct.pack(">I", len(body)) + kind + body + struct.pack(">I", zlib.crc32(kind + body) & 0xFFFFFFFF)

    raw = b"".join(b"\x00" + row for row in rows)
    with open(path, "wb") as handle:
        handle.write(b"\x89PNG\r\n\x1a\n")
        handle.write(chunk(b"IHDR", struct.pack(">IIBBBBB", width, len(rows), 8, 2, 0, 0, 0)))
        handle.write(chunk(b"IDAT", zlib.compress(raw, 6)))
        handle.write(chunk(b"IEND", b""))


def layout(sizes: list, columns: int, width: int) -> tuple:
    heights = [max(1, round(h * width / w)) for w, h in sizes]
    row_heights = [max(heights[i:i + columns]) for i in range(0, len(heights), columns)]
    return columns * (width + GAP) + GAP, sum(row_heights) + GAP * (len(row_heights) + 1), row_heights


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("out")
    parser.add_argument("images", nargs="+")
    parser.add_argument("--columns", type=int, default=4)
    parser.add_argument("--width", type=int, default=400)
    args = parser.parse_args()

    sizes = [size_of(p) for p in args.images]
    columns = max(1, min(args.columns, len(sizes)))
    width = args.width
    while width > 8:
        canvas_w, canvas_h, row_heights = layout(sizes, columns, width)
        if max(canvas_w, canvas_h) <= LONG_SIDE:
            break
        width = min(width - 1, int(width * LONG_SIDE / max(canvas_w, canvas_h)))
    else:
        sys.exit(f"{len(sizes)} images do not fit in {LONG_SIDE} px; split them into several montages")

    white = b"\xff" * (canvas_w * 3)
    canvas = [bytearray(white) for _ in range(canvas_h)]
    with tempfile.TemporaryDirectory() as work:
        y = GAP
        for r, row_height in enumerate(row_heights):
            x = GAP
            for path in args.images[r * columns:(r + 1) * columns]:
                tile_w, tile_rows = scaled(path, width, work)
                tile_w = min(tile_w, width)
                for dy, line in enumerate(tile_rows[:row_height]):
                    canvas[y + dy][x * 3:(x + tile_w) * 3] = line[:tile_w * 3]
                x += width + GAP
            y += row_height + GAP

    os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
    write_png(args.out, canvas_w, canvas)
    order = "\n".join(f"{i + 1}. {os.path.basename(p)}" for i, p in enumerate(args.images))
    with open(args.out + ".txt", "w", encoding="utf-8") as handle:
        handle.write(order + "\n")
    print(f"montage {args.out} ({canvas_w}x{canvas_h}, {len(sizes)} images, {columns} columns, tile width {width})")
    print(order)
    return 0


if __name__ == "__main__":
    sys.exit(main())
