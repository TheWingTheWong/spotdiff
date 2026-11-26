"""Generate SpotdiffBlock.ttf: an Ahem-like font that covers every Unicode code point.

Ahem (the W3C test font) draws every Latin glyph as a 1em square, which removes text shaping and
font metric differences from layout comparisons. But it only covers Latin, so Arabic, CJK,
Cyrillic or emoji text falls back to whatever system font each engine picks, and the boxes drift
apart. This font maps all of Unicode to one of three glyphs (square, blank space, zero-width),
using a cmap format 13 "many-to-one" subtable, so no character ever falls back.

Metrics follow Ahem: 1000 units per em, ascent 800, descent 200, square from y=-200 to y=800.
The file is generated, not hand-edited; `python -m spotdiff.fontgen` rewrites it.
"""
from __future__ import annotations

import struct
from pathlib import Path

UPEM = 1000
ASCENT, DESCENT = 800, 200

GLYPH_NOTDEF, GLYPH_SPACE, GLYPH_BLOCK, GLYPH_ZERO = 0, 1, 2, 3

# Characters drawn as a blank 1em advance.
SPACES = [0x20, 0xA0, 0x1680, *range(0x2000, 0x200B), 0x202F, 0x205F, 0x3000]
# Default-ignorable and zero-width characters: zero advance, no outline.
ZERO_WIDTH = [0xAD, 0x34F, 0x61C, 0x115F, 0x1160, 0x17B4, 0x17B5, *range(0x180B, 0x1810),
              *range(0x200B, 0x2010), *range(0x202A, 0x202F), *range(0x2060, 0x2070), 0x3164,
              *range(0xFE00, 0xFE10), 0xFEFF, 0xFFA0, *range(0xFFF0, 0xFFF9),
              *range(0xE0000, 0xE1000)]


def glyph_for(cp: int) -> int:
    if cp < 0x20 or 0x7F <= cp < 0xA0 or 0xD800 <= cp <= 0xDFFF:
        return GLYPH_ZERO
    if cp in _SPACE_SET:
        return GLYPH_SPACE
    if cp in _ZERO_SET:
        return GLYPH_ZERO
    return GLYPH_BLOCK


_SPACE_SET = set(SPACES)
_ZERO_SET = set(ZERO_WIDTH)


def cmap_groups(limit: int = 0x110000) -> list[tuple[int, int, int]]:
    """Run-length groups (start, end, glyph) covering [0, limit)."""
    special = sorted(_SPACE_SET | _ZERO_SET | set(range(0x20)) | set(range(0x7F, 0xA0)))
    special = [c for c in special if c < limit]
    groups: list[tuple[int, int, int]] = []

    def add(s: int, e: int, g: int) -> None:
        if groups and groups[-1][2] == g and groups[-1][1] + 1 == s:
            groups[-1] = (groups[-1][0], e, g)
        else:
            groups.append((s, e, g))

    cur = 0
    for c in special:
        if c > cur:
            _add_range(add, cur, c - 1)
        add(c, c, glyph_for(c))
        cur = c + 1
    if cur < limit:
        _add_range(add, cur, limit - 1)
    return groups


def _add_range(add, s: int, e: int) -> None:
    # Surrogates map to the zero glyph; everything else in a gap is a block.
    if s <= 0xDFFF and e >= 0xD800:
        if s < 0xD800:
            add(s, 0xD7FF, GLYPH_BLOCK)
        add(max(s, 0xD800), min(e, 0xDFFF), GLYPH_ZERO)
        if e > 0xDFFF:
            add(0xE000, e, GLYPH_BLOCK)
    else:
        add(s, e, GLYPH_BLOCK)


def _checksum(data: bytes) -> int:
    data += b"\0" * (-len(data) % 4)
    return sum(struct.unpack(f">{len(data) // 4}I", data)) & 0xFFFFFFFF


def _glyf_square(xmin: int, ymin: int, xmax: int, ymax: int) -> bytes:
    # One closed contour of 4 on-curve points, absolute coords encoded as int16 deltas.
    pts = [(xmin, ymin), (xmin, ymax), (xmax, ymax), (xmax, ymin)]
    out = struct.pack(">hhhhh", 1, xmin, ymin, xmax, ymax)
    out += struct.pack(">H", 3)  # endPtsOfContours
    out += struct.pack(">H", 0)  # instructionLength
    out += bytes([0x01] * 4)  # flags: on curve, 16-bit deltas for x and y
    px = py = 0
    xs, ys = b"", b""
    for x, y in pts:
        xs += struct.pack(">h", x - px)
        ys += struct.pack(">h", y - py)
        px, py = x, y
    out += xs + ys
    return out + b"\0" * (-len(out) % 4)


def _cmap() -> bytes:
    groups = cmap_groups()
    # (3,10) format 13: many-to-one ranges over the full Unicode range.
    f13 = struct.pack(">HHIII", 13, 0, 16 + 12 * len(groups), 0, len(groups))
    for s, e, g in groups:
        f13 += struct.pack(">III", s, e, g)
    # (3,1) format 4: a compatibility subtable for the BMP, one segment per code point is too big,
    # so map the BMP groups with idRangeOffset into a shared glyph array.
    bmp = [(s, min(e, 0xFFFE), g) for s, e, g in groups if s <= 0xFFFE]
    segs = bmp + [(0xFFFF, 0xFFFF, 0)]
    n = len(segs)
    ends = b"".join(struct.pack(">H", e) for _, e, _ in segs)
    starts = b"".join(struct.pack(">H", s) for s, _, _ in segs)
    # Every segment maps all its codes to one glyph: use idDelta when the range has one code,
    # otherwise point idRangeOffset at a glyph array that repeats the glyph id.
    deltas, offsets, glyph_array = [], [], []
    for i, (s, e, g) in enumerate(segs):
        if s == e or g == 0:
            deltas.append((g - s) & 0xFFFF)
            offsets.append(0)
        else:
            # offset (bytes) from this idRangeOffset entry to glyph_array[k] for code s
            k = len(glyph_array)
            glyph_array.extend([g] * (e - s + 1))
            offsets.append(2 * (n - i) + 2 * k)
            deltas.append(0)
    # Keep format 4 small: if the glyph array would exceed the 64 KiB subtable limit, fall back
    # to Latin-1 only in format 4 (format 13 still covers everything).
    if 16 + 8 * n + 2 * len(glyph_array) > 0xFFFF:
        return _cmap_small(f13)
    seg2 = 2 * n
    search = 2 ** (n.bit_length() - 1) * 2
    f4 = struct.pack(">HHHHHHH", 4, 0, 0, seg2, search, (n.bit_length() - 1), seg2 - search)
    f4 += ends + b"\0\0" + starts
    f4 += b"".join(struct.pack(">H", d) for d in deltas)
    f4 += b"".join(struct.pack(">H", o) for o in offsets)
    f4 += b"".join(struct.pack(">H", g) for g in glyph_array)
    f4 = f4[:2] + struct.pack(">H", len(f4)) + f4[4:]
    return _cmap_pack(f4, f13)


def _cmap_small(f13: bytes) -> bytes:
    segs = []
    for s, e, g in cmap_groups(0x100):
        segs.append((s, e, g))
    segs.append((0xFFFF, 0xFFFF, 0))
    n = len(segs)
    glyph_array, deltas, offsets = [], [], []
    for i, (s, e, g) in enumerate(segs):
        if s == e or g == 0:
            deltas.append((g - s) & 0xFFFF)
            offsets.append(0)
        else:
            k = len(glyph_array)
            glyph_array.extend([g] * (e - s + 1))
            offsets.append(2 * (n - i) + 2 * k)
            deltas.append(0)
    seg2 = 2 * n
    search = 2 ** (n.bit_length() - 1) * 2
    f4 = struct.pack(">HHHHHHH", 4, 0, 0, seg2, search, (n.bit_length() - 1), seg2 - search)
    f4 += b"".join(struct.pack(">H", e) for _, e, _ in segs) + b"\0\0"
    f4 += b"".join(struct.pack(">H", s) for s, _, _ in segs)
    f4 += b"".join(struct.pack(">H", d) for d in deltas)
    f4 += b"".join(struct.pack(">H", o) for o in offsets)
    f4 += b"".join(struct.pack(">H", g) for g in glyph_array)
    f4 = f4[:2] + struct.pack(">H", len(f4)) + f4[4:]
    return _cmap_pack(f4, f13)


def _cmap_pack(f4: bytes, f13: bytes) -> bytes:
    hdr = struct.pack(">HH", 0, 2)
    off4 = 4 + 8 * 2
    off13 = off4 + len(f4) + (-len(f4) % 4)
    hdr += struct.pack(">HHI", 3, 1, off4) + struct.pack(">HHI", 3, 10, off13)
    return hdr + f4 + b"\0" * (-len(f4) % 4) + f13


def _name(family: str) -> bytes:
    recs = [(1, family), (2, "Regular"), (3, f"{family}-Regular"), (4, family),
            (5, "Version 1.000"), (6, f"{family}-Regular"),
            (0, "Generated by spotdiff; dedicated to the public domain (CC0)")]
    recs.sort()
    strings = b""
    entries = b""
    for nid, s in recs:
        data = s.encode("utf-16-be")
        entries += struct.pack(">HHHHHH", 3, 1, 0x409, nid, len(data), len(strings))
        strings += data
    return struct.pack(">HHH", 0, len(recs), 6 + 12 * len(recs)) + entries + strings


def build(family: str = "SpotdiffBlock") -> bytes:
    glyphs = [
        _glyf_square(0, -DESCENT, UPEM, ASCENT),  # .notdef
        b"",  # space
        _glyf_square(0, -DESCENT, UPEM, ASCENT),  # block
        b"",  # zero width
    ]
    advances = [UPEM, UPEM, UPEM, 0]
    glyf = b"".join(glyphs)
    loca, off = b"", 0
    for g in glyphs:
        loca += struct.pack(">I", off)
        off += len(g)
    loca += struct.pack(">I", off)
    n = len(glyphs)
    head = struct.pack(">HHIIIHHqqhhhhHHhhh", 1, 0, 0x00010000, 0, 0x5F0F3CF5, 0x000B, UPEM,
                       0, 0, 0, -DESCENT, UPEM, ASCENT, 0, 8, 2, 1, 0)
    hhea = struct.pack(">HHhhhHhhhhhhhhhhhH", 1, 0, ASCENT, -DESCENT, 0, UPEM, 0, 0, UPEM, 1, 0,
                       0, 0, 0, 0, 0, 0, n)
    maxp = struct.pack(">IHHHHHHHHHHHHHH", 0x00010000, n, 4, 1, 0, 0, 2, 0, 0, 0, 0, 0, 0, 0, 0)
    hmtx = b"".join(struct.pack(">Hh", a, 0) for a in advances)
    os2 = struct.pack(
        ">HhHHHhhhhhhhhhhh", 4, UPEM, 400, 5, 0, 650, 700, 0, 140, 650, 700, 0, 480, 50, 250, 0
    )
    os2 += bytes(10)  # panose
    os2 += struct.pack(">IIII", 0xFFFFFFFF, 0xFFFFFFFF, 0xFFFFFFFF, 0xFFFFFFFF)  # unicode ranges
    os2 += b"SPDF" + struct.pack(">HHH", 0xC0, 0x20, 0xFFFF)  # REGULAR | USE_TYPO_METRICS
    os2 += struct.pack(">hhhHH", ASCENT, -DESCENT, 0, ASCENT, DESCENT)
    os2 += struct.pack(">II", 0xFFFFFFFF, 0xFFFFFFFF)  # code page ranges
    os2 += struct.pack(">hhHHH", 500, ASCENT, 0, 0x20, 0)
    post = struct.pack(">IIhhIIIII", 0x00030000, 0, -100, 50, 1, 0, 0, 0, 0)
    tables = {
        b"OS/2": os2, b"cmap": _cmap(), b"glyf": glyf, b"head": head, b"hhea": hhea,
        b"hmtx": hmtx, b"loca": loca, b"maxp": maxp, b"name": _name(family), b"post": post,
    }
    tags = sorted(tables)
    num = len(tags)
    es = num.bit_length() - 1
    out = struct.pack(">IHHHH", 0x00010000, num, (2 ** es) * 16, es, num * 16 - (2 ** es) * 16)
    offset = 12 + 16 * num
    directory, body = b"", b""
    head_offset = 0
    for t in tags:
        data = tables[t]
        if t == b"head":
            head_offset = offset
        directory += struct.pack(">4sIII", t, _checksum(data), offset, len(data))
        padded = data + b"\0" * (-len(data) % 4)
        body += padded
        offset += len(padded)
    font = bytearray(out + directory + body)
    adj = (0xB1B0AFBA - _checksum(bytes(font))) & 0xFFFFFFFF
    font[head_offset + 8: head_offset + 12] = struct.pack(">I", adj)
    return bytes(font)


def lookup(font: bytes, cp: int) -> int:
    """Map a code point through the font's format 13 subtable (used by tests)."""
    num = struct.unpack(">H", font[4:6])[0]
    for i in range(num):
        tag, _, off, _ = struct.unpack(">4sIII", font[12 + 16 * i: 28 + 16 * i])
        if tag == b"cmap":
            cmap = font[off:]
            n = struct.unpack(">H", cmap[2:4])[0]
            for j in range(n):
                pid, eid, sub = struct.unpack(">HHI", cmap[4 + 8 * j: 12 + 8 * j])
                if (pid, eid) == (3, 10):
                    t = cmap[sub:]
                    count = struct.unpack(">I", t[12:16])[0]
                    for k in range(count):
                        s, e, g = struct.unpack(">III", t[16 + 12 * k: 28 + 12 * k])
                        if s <= cp <= e:
                            return g
                    return 0
    raise ValueError("no format 13 cmap")


PATH = Path(__file__).parent / "assets" / "SpotdiffBlock.ttf"

if __name__ == "__main__":
    PATH.write_bytes(build())
    print(PATH, PATH.stat().st_size, "bytes")
