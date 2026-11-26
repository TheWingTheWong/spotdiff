import struct
import unittest
import zlib

from spotdiff.png import decode, region_diff


def encode(w, h, pixels, filt=0):
    """Tiny RGB PNG encoder for tests (filter type per row = filt, only 0 or 1 supported)."""
    raw = b""
    for y in range(h):
        row = bytes(c for x in range(w) for c in pixels[y][x])
        if filt == 1:
            sub = bytearray(row)
            for i in range(len(row) - 1, 2, -1):
                sub[i] = (row[i] - row[i - 3]) & 255
            row = bytes(sub)
        raw += bytes([filt]) + row

    def chunk(k, b):
        return struct.pack(">I", len(b)) + k + b + struct.pack(">I", zlib.crc32(k + b) & 0xFFFFFFFF)

    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b""))


class PngTest(unittest.TestCase):
    def test_round_trip_filters(self):
        px = [[(x * 10 % 256, y * 20 % 256, (x + y) * 7 % 256) for x in range(9)] for y in range(5)]
        for f in (0, 1):
            img = decode(encode(9, 5, px, f))
            self.assertEqual((img.width, img.height, img.channels), (9, 5, 3))
            self.assertEqual(img.pixel(4, 3), px[3][4])

    def test_region_diff(self):
        white = [[(255, 255, 255)] * 20 for _ in range(10)]
        other = [row[:] for row in white]
        for y in range(2, 4):
            for x in range(5, 8):
                other[y][x] = (0, 0, 0)
        a, b = decode(encode(20, 10, white)), decode(encode(20, 10, other))
        d, t = region_diff(a, b, (5, 2, 3, 2), pad=0)
        self.assertEqual((d, t), (6, 6))
        self.assertEqual(region_diff(a, b, (12, 5, 4, 4), pad=0)[0], 0)

    def test_real_screenshot_decodes(self):
        from pathlib import Path
        shots = sorted(Path(__file__).resolve().parent.parent.glob("results/repros/*/chrome.png"))
        if not shots:
            self.skipTest("no committed screenshots")
        img = decode(shots[0].read_bytes())
        self.assertEqual((img.width, img.height), (1280, 800))


if __name__ == "__main__":
    unittest.main()
