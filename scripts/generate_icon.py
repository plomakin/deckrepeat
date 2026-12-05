#!/usr/bin/env python3
"""Generate 512x512 full-bleed square PNG icon from assets/icon.svg and verify corners."""

import shutil
import struct
import subprocess
import zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SVG_PATH = ROOT / "assets" / "icon.svg"
PNG_PATH = ROOT / "assets" / "icon.png"


def _read_png_rgba(path: Path) -> tuple[int, int, bytes]:
    data = path.read_bytes()
    if data[:8] != b"\x89PNG\r\n\x1a\n":
        raise ValueError("Not a valid PNG file")
    pos = 8
    width = height = 0
    bit_depth = color_type = 0
    idat = bytearray()
    while pos < len(data):
        length = struct.unpack(">I", data[pos : pos + 4])[0]
        ctype = data[pos + 4 : pos + 8]
        chunk = data[pos + 8 : pos + 8 + length]
        pos += 12 + length
        if ctype == b"IHDR":
            width, height, bit_depth, color_type, _, _, _ = struct.unpack(">IIBBBBB", chunk)
        elif ctype == b"IDAT":
            idat.extend(chunk)
        elif ctype == b"IEND":
            break
    if bit_depth != 8 or color_type not in (2, 6):
        raise ValueError(f"Unsupported PNG format bit_depth={bit_depth} color_type={color_type}")
    bpp = 4 if color_type == 6 else 3
    raw = zlib.decompress(bytes(idat))
    stride = width * bpp
    out = bytearray(width * height * 4)
    prev = bytearray(stride)
    idx = 0
    for y in range(height):
        filt = raw[idx]
        idx += 1
        row = bytearray(raw[idx : idx + stride])
        idx += stride
        if filt == 1:
            for i in range(bpp, stride):
                row[i] = (row[i] + row[i - bpp]) & 0xFF
        elif filt == 2:
            for i in range(stride):
                row[i] = (row[i] + prev[i]) & 0xFF
        elif filt == 3:
            for i in range(stride):
                left = row[i - bpp] if i >= bpp else 0
                row[i] = (row[i] + ((left + prev[i]) >> 1)) & 0xFF
        elif filt == 4:
            for i in range(stride):
                a = row[i - bpp] if i >= bpp else 0
                b = prev[i]
                c = prev[i - bpp] if i >= bpp else 0
                p = a + b - c
                pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
                pr = a if (pa <= pb and pa <= pc) else (b if pb <= pc else c)
                row[i] = (row[i] + pr) & 0xFF
        prev = row
        for x in range(width):
            di = (y * width + x) * 4
            si = x * bpp
            out[di : di + 3] = row[si : si + 3]
            out[di + 3] = row[si + 3] if bpp == 4 else 255
    return width, height, bytes(out)


def _write_png_rgba(path: Path, width: int, height: int, rgba: bytes) -> None:
    def chunk(ctype: bytes, payload: bytes) -> bytes:
        crc = zlib.crc32(ctype + payload) & 0xFFFFFFFF
        return struct.pack(">I", len(payload)) + ctype + payload + struct.pack(">I", crc)

    raw = bytearray()
    stride = width * 4
    for y in range(height):
        raw.append(0)
        raw.extend(rgba[y * stride : (y + 1) * stride])
    ihdr = struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0)
    idat = zlib.compress(bytes(raw), 9)
    png = b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) + chunk(b"IDAT", idat) + chunk(b"IEND", b"")
    path.write_bytes(png)


def _render_fallback_png(path: Path) -> None:
    """Pure-Python rasterizer matching icon.svg with opaque square background."""
    w = h = 512
    buf = bytearray(w * h * 4)

    def blend_pixel(x: int, y: int, r: int, g: int, b: int, a: float) -> None:
        if x < 0 or y < 0 or x >= w or y >= h or a <= 0.0:
            return
        i = (y * w + x) * 4
        inv = 1.0 - a
        buf[i] = int(buf[i] * inv + r * a)
        buf[i + 1] = int(buf[i + 1] * inv + g * a)
        buf[i + 2] = int(buf[i + 2] * inv + b * a)
        buf[i + 3] = 255

    for y in range(h):
        for x in range(w):
            t = (x + y) / (w + h - 2)
            r = int(0x0F * (1 - t) + 0x1E * t)
            g = int(0x17 * (1 - t) + 0x29 * t)
            b = int(0x2A * (1 - t) + 0x3B * t)
            i = (y * w + x) * 4
            buf[i] = r
            buf[i + 1] = g
            buf[i + 2] = b
            buf[i + 3] = 255

    def fill_round_rect(x0: int, y0: int, rw: int, rh: int, rad: int, col_top: tuple[int, int, int], col_bot: tuple[int, int, int] | None = None, alpha: float = 1.0) -> None:
        if col_bot is None:
            col_bot = col_top
        x1, y1 = x0 + rw, y0 + rh
        for y in range(max(0, y0), min(h, y1)):
            ty = (y - y0) / max(1, rh - 1)
            cr = int(col_top[0] * (1 - ty) + col_bot[0] * ty)
            cg = int(col_top[1] * (1 - ty) + col_bot[1] * ty)
            cb = int(col_top[2] * (1 - ty) + col_bot[2] * ty)
            for x in range(max(0, x0), min(w, x1)):
                cx = max(x0 + rad, min(x, x1 - 1 - rad))
                cy = max(y0 + rad, min(y, y1 - 1 - rad))
                dx = x - cx
                dy = y - cy
                if dx * dx + dy * dy <= rad * rad:
                    blend_pixel(x, y, cr, cg, cb, alpha)

    def fill_circle(cx: int, cy: int, rad: int, col: tuple[int, int, int], alpha: float = 1.0) -> None:
        for y in range(max(0, cy - rad), min(h, cy + rad + 1)):
            for x in range(max(0, cx - rad), min(w, cx + rad + 1)):
                if (x - cx) ** 2 + (y - cy) ** 2 <= rad * rad:
                    blend_pixel(x, y, col[0], col[1], col[2], alpha)

    def draw_segment(x0: float, y0: float, x1: float, y1: float, thickness: float, col: tuple[int, int, int]) -> None:
        rad = thickness / 2.0
        minx = max(0, int(min(x0, x1) - rad - 1))
        maxx = min(w - 1, int(max(x0, x1) + rad + 1))
        miny = max(0, int(min(y0, y1) - rad - 1))
        maxy = min(h - 1, int(max(y0, y1) + rad + 1))
        dx, dy = x1 - x0, y1 - y0
        len2 = dx * dx + dy * dy or 1.0
        for y in range(miny, maxy + 1):
            for x in range(minx, maxx + 1):
                t = max(0.0, min(1.0, ((x - x0) * dx + (y - y0) * dy) / len2))
                px, py = x0 + t * dx, y0 + t * dy
                if (x - px) ** 2 + (y - py) ** 2 <= rad * rad:
                    blend_pixel(x, y, col[0], col[1], col[2], 1.0)

    fill_round_rect(0, 0, 512, 10, 0, (0x38, 0xBD, 0xF8), alpha=0.28)
    fill_round_rect(0, 502, 512, 10, 0, (0x02, 0x06, 0x17), alpha=0.70)
    fill_round_rect(128, 68, 286, 340, 22, (0x0B, 0x12, 0x20), alpha=0.55)
    fill_round_rect(114, 82, 288, 340, 22, (0x1D, 0x4E, 0xD8), alpha=0.88)
    fill_round_rect(98, 98, 288, 340, 22, (0x02, 0x84, 0xC7), alpha=0.92)
    fill_round_rect(82, 114, 292, 332, 22, (0xFF, 0xFF, 0xFF), (0xEF, 0xF6, 0xFF))
    fill_round_rect(82, 114, 292, 22, 10, (0x38, 0xBD, 0xF8), (0x25, 0x63, 0xEB))
    fill_round_rect(82, 126, 292, 10, 0, (0x38, 0xBD, 0xF8), (0x25, 0x63, 0xEB))

    fill_round_rect(116, 172, 144, 22, 8, (0x0F, 0x17, 0x2A))
    fill_round_rect(116, 210, 224, 36, 10, (0xDB, 0xEA, 0xFE))
    fill_round_rect(128, 222, 166, 12, 6, (0x25, 0x63, 0xEB))
    fill_round_rect(116, 270, 224, 4, 2, (0xCB, 0xD5, 0xE1))
    fill_round_rect(116, 296, 206, 16, 7, (0x33, 0x41, 0x55), alpha=0.85)
    fill_round_rect(116, 328, 172, 16, 7, (0x47, 0x55, 0x69), alpha=0.70)
    fill_round_rect(116, 360, 132, 16, 7, (0x64, 0x74, 0x8B), alpha=0.55)

    for cx, col in [(132, (0xEF, 0x44, 0x44)), (164, (0xF5, 0x9E, 0x0B)),
                    (196, (0x10, 0xB9, 0x81)), (228, (0x38, 0xBD, 0xF8))]:
        fill_circle(cx, 410, 10, col)

    fill_circle(380, 396, 56, (0x0F, 0x17, 0x2A), alpha=0.35)
    fill_circle(376, 392, 52, (0x10, 0xB9, 0x81))
    draw_segment(356, 392, 370, 406, 12, (0xFF, 0xFF, 0xFF))
    draw_segment(370, 406, 398, 376, 12, (0xFF, 0xFF, 0xFF))

    _write_png_rgba(path, w, h, bytes(buf))


def verify_square_icon(path: Path) -> None:
    w, h, rgba = _read_png_rgba(path)
    assert (w, h) == (512, 512), f"Expected 512x512 icon, got {w}x{h}"
    for cx, cy in [(0, 0), (511, 0), (0, 511), (511, 511)]:
        alpha = rgba[(cy * w + cx) * 4 + 3]
        assert alpha == 255, f"Corner ({cx},{cy}) is not opaque (alpha={alpha})"
    print(f"Verified 512x512 full-bleed square icon with opaque corners: {path}")


def main() -> None:
    PNG_PATH.parent.mkdir(parents=True, exist_ok=True)
    rendered = False

    if shutil.which("rsvg-convert"):
        subprocess.run(
            ["rsvg-convert", "-w", "512", "-h", "512", str(SVG_PATH), "-o", str(PNG_PATH)],
            check=True,
        )
        rendered = True
    elif shutil.which("devbox"):
        try:
            subprocess.run(
                ["devbox", "rsvg-convert", "-w", "512", "-h", "512", str(SVG_PATH), "-o", str(PNG_PATH)],
                check=True,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            rendered = True
        except Exception:
            rendered = False

    if not rendered:
        _render_fallback_png(PNG_PATH)

    verify_square_icon(PNG_PATH)


if __name__ == "__main__":
    main()
