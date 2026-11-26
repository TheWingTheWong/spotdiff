"""Minimal PNG decoder (8-bit RGB/RGBA/gray, non-interlaced) and a region pixel diff.

Enough for browser screenshots; used to tell differences that change pixels from differences
that only change the box an engine reports.
"""
from __future__ import annotations

import math
import struct
import zlib
from dataclasses import dataclass


@dataclass
class Image:
    width: int
    height: int
    channels: int
    data: bytearray  # row-major, `channels` bytes per pixel

    def pixel(self, x: int, y: int) -> tuple[int, ...]:
        i = (y * self.width + x) * self.channels
        return tuple(self.data[i:i + self.channels])


def _paeth(a: int, b: int, c: int) -> int:
    p = a + b - c
    pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
    if pa <= pb and pa <= pc:
        return a
    return b if pb <= pc else c


def decode(raw: bytes) -> Image:
    if raw[:8] != b"\x89PNG\r\n\x1a\n":
        raise ValueError("not a PNG")
    pos, idat = 8, []
    width = height = depth = ctype = interlace = 0
    while pos < len(raw):
        length, kind = struct.unpack(">I4s", raw[pos:pos + 8])
        body = raw[pos + 8:pos + 8 + length]
        pos += 12 + length
        if kind == b"IHDR":
            width, height, depth, ctype, _, _, interlace = struct.unpack(">IIBBBBB", body)
        elif kind == b"IDAT":
            idat.append(body)
        elif kind == b"IEND":
            break
    if depth != 8 or interlace or ctype not in (0, 2, 4, 6):
        raise ValueError(f"unsupported PNG (depth {depth}, colour type {ctype}, interlace {interlace})")
    ch = {0: 1, 2: 3, 4: 2, 6: 4}[ctype]
    data = zlib.decompress(b"".join(idat))
    stride = width * ch
    out = bytearray(height * stride)
    prev = bytearray(stride)
    p = 0
    for y in range(height):
        f = data[p]
        line = bytearray(data[p + 1:p + 1 + stride])
        p += 1 + stride
        if f == 1:
            for i in range(ch, stride):
                line[i] = (line[i] + line[i - ch]) & 255
        elif f == 2:
            for i in range(stride):
                line[i] = (line[i] + prev[i]) & 255
        elif f == 3:
            for i in range(stride):
                left = line[i - ch] if i >= ch else 0
                line[i] = (line[i] + ((left + prev[i]) >> 1)) & 255
        elif f == 4:
            for i in range(stride):
                left = line[i - ch] if i >= ch else 0
                upleft = prev[i - ch] if i >= ch else 0
                line[i] = (line[i] + _paeth(left, prev[i], upleft)) & 255
        out[y * stride:(y + 1) * stride] = line
        prev = line
    return Image(width, height, ch, out)


def region_diff(a: Image, b: Image, box: tuple[float, float, float, float], tol: int = 48,
                pad: int = 2) -> tuple[int, int]:
    """(differing pixels, pixels compared) inside box (x, y, w, h), padded, RGB channels only."""
    x0 = max(0, int(box[0]) - pad)
    y0 = max(0, int(box[1]) - pad)
    x1 = min(a.width, b.width, math.ceil(box[0] + box[2]) + pad)
    y1 = min(a.height, b.height, math.ceil(box[1] + box[3]) + pad)
    diff = total = 0
    ca, cb = a.channels, b.channels
    for y in range(y0, y1):
        ra, rb = y * a.width * ca, y * b.width * cb
        for x in range(x0, x1):
            pa = a.data[ra + x * ca: ra + x * ca + 3] if ca >= 3 else a.data[ra + x * ca: ra + x * ca + 1] * 3
            pb = b.data[rb + x * cb: rb + x * cb + 3] if cb >= 3 else b.data[rb + x * cb: rb + x * cb + 1] * 3
            total += 1
            if max(abs(pa[0] - pb[0]), abs(pa[1] - pb[1]), abs(pa[2] - pb[2])) > tol:
                diff += 1
    return diff, total
