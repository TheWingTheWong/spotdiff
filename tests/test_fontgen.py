import struct
import unittest

from spotdiff import fontgen


def tables(font):
    num = struct.unpack(">H", font[4:6])[0]
    out = {}
    for i in range(num):
        tag, chk, off, ln = struct.unpack(">4sIII", font[12 + 16 * i: 28 + 16 * i])
        out[tag] = (chk, off, ln)
    return out


class FontTest(unittest.TestCase):
    def setUp(self):
        self.font = fontgen.build()

    def test_committed_font_is_current(self):
        self.assertEqual(fontgen.PATH.read_bytes(), self.font)

    def test_table_checksums_and_adjustment(self):
        t = tables(self.font)
        for tag in [b"cmap", b"glyf", b"head", b"hhea", b"hmtx", b"loca", b"maxp", b"name", b"post", b"OS/2"]:
            self.assertIn(tag, t)
        for tag, (chk, off, ln) in t.items():
            data = bytearray(self.font[off: off + ln])
            if tag == b"head":
                data[8:12] = b"\0\0\0\0"
            self.assertEqual(fontgen._checksum(bytes(data)), chk, tag)
        self.assertEqual(fontgen._checksum(self.font), 0xB1B0AFBA)

    def test_every_code_point_maps(self):
        for cp in range(0, 0x110000, 97):
            g = fontgen.lookup(self.font, cp)
            self.assertEqual(g, fontgen.glyph_for(cp), hex(cp))
        for cp, g in [(0x41, 2), (0x20, 1), (0x3000, 1), (0x200B, 3), (0x1F600, 2), (0x4E2D, 2)]:
            self.assertEqual(fontgen.lookup(self.font, cp), g)

    def test_groups_cover_everything_once(self):
        groups = fontgen.cmap_groups()
        self.assertEqual(groups[0][0], 0)
        self.assertEqual(groups[-1][1], 0x10FFFF)
        for (s1, e1, _), (s2, _, _) in zip(groups, groups[1:]):
            self.assertEqual(e1 + 1, s2)


if __name__ == "__main__":
    unittest.main()
